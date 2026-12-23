import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import forecast_notifications as f
import test_forecast_service as fixtures
from forecast_service import checksum,identity,write_once

class NotificationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.now=datetime(2026,12,3,10,tzinfo=f.MOSCOW).timestamp()
  self.r=fixtures.ForecastTests().forecast()
  self.r.update(kickoff=self.now-20000,created=self.now-24000)
  write_once(self.root/'observations'/(identity(self.r)+'.json'),dict(forecast=self.r,sha256=checksum(self.r)))
  self.calls=[]
 def tearDown(self):self.tmp.cleanup()
 def send(self,text):self.calls.append(text);return {'message_id':17}
 def result(self,score=None):
  score=self.r['score'] if score is None else score
  value=dict(forecast_sha256=checksum(self.r),match_id=self.r['match_id'],competition=self.r['competition'],score_90=score,actual=f.outcome(score))
  write_once(self.root/'results'/(identity(self.r)+'.json'),value)
 def test_no_result_no_celebration_then_exact_once(self):
  f.initialize(self.root,self.now)
  self.assertEqual(f.watch(self.root,self.send,self.now),[])
  self.result()
  self.assertEqual(len(f.watch(self.root,self.send,self.now)),1)
  self.assertIn('БИНГУЛЕТТИ!',self.calls[0])
  self.assertEqual(f.watch(self.root,self.send,self.now),[])
 def test_baseline_and_reinstall_do_not_replay(self):
  self.result();f.initialize(self.root,self.now)
  self.assertFalse(f.initialize(self.root,self.now+100))
  self.assertEqual(f.watch(self.root,self.send,self.now),[])
 def test_italian_supercup_exact_once(self):
  from dataclasses import replace
  from live_football import Goal
  from football_predictions import Predictions
  import forecast_service as service
  m=replace(fixtures.ForecastTests().match('Суперкубок Италии.'),home='Интер',away='Лацио',id='fnk:2026:26062')
  f.initialize(self.root,m.kickoff-7200)
  engine=Predictions(None,clock=lambda:m.kickoff-3600,fetcher=lambda url:'')
  with patch('football_predictions.team_index',return_value={'интер':'home','лацио':'away'}), \
       patch('football_predictions.canonical',side_effect=str.lower), \
       patch('football_predictions.results',return_value=[]), \
       patch('football_predictions.estimate',return_value=dict(probabilities=[37,19,44],score=[1,2])):
   r=service.register(service.build(engine,m),self.root)
  self.assertEqual(r['method'],'recent_form_poisson')
  final=replace(m,status='finished',home_score=1,away_score=2,goals=tuple(
   Goal(str(t),s,f'{t}′','Игрок','goal','') for t,s in [(29,(0,1)),(56,(0,2)),(76,(1,2))]))
  now=m.kickoff+7300
  self.assertEqual(service.settle(r,replace(final,goals=()),self.root,now),'regulation_unconfirmed')
  self.assertFalse(f.watch(self.root,self.send,now))
  self.assertEqual(service.settle(r,final,self.root,now),'recorded')
  self.assertEqual(f.watch(self.root,self.send,now),[identity(r)])
  self.assertIn('Интер — Лацио · 1:2',self.calls[0])
  self.assertFalse(f.watch(self.root,self.send,now))
 def test_wrong_score_does_not_celebrate(self):
  f.initialize(self.root,self.now);self.result([3,1])
  self.assertEqual(f.watch(self.root,self.send,self.now),[])
 def test_tampered_result_blocks(self):
  f.initialize(self.root,self.now);self.result()
  path=self.root/'results'/(identity(self.r)+'.json')
  value=json.loads(path.read_text());value['forecast_sha256']='bad';path.write_text(json.dumps(value))
  with self.assertRaises(ValueError):f.watch(self.root,self.send,self.now)
  self.assertEqual(self.calls,[])
 def test_uncertain_never_retried(self):
  directory=self.root/'send'
  def timeout(text):raise TimeoutError()
  with self.assertRaises(TimeoutError):f.publish_once(directory,'test',timeout)
  self.assertTrue((directory/'uncertain.json').exists())
  self.assertEqual(f.publish_once(directory,'test',self.send),'already_attempted')
  self.assertEqual(self.calls,[])
 def test_no_ack_is_uncertain(self):
  with self.assertRaises(ValueError):f.publish_once(self.root/'send','test',lambda text:{})
  self.assertTrue((self.root/'send/uncertain.json').exists())
 def test_calendar_midnight_and_pending(self):
  start,end=f.daily_period(datetime(2026,12,3,10,tzinfo=f.MOSCOW))
  self.assertEqual(str(start.date()),'2026-12-02');self.assertEqual(end.hour,0)
  text=f.daily_text({'russian_cup':dict(total=3,settled=2,correct=1,exact=1)},start)
  self.assertIn('1/2 (50%)',text);self.assertIn('Ждут подтверждения: <b>1</b>',text)
 def test_preview_does_not_mark_sent(self):
  f.initialize(self.root,self.now);self.result()
  with patch('builtins.print'):f.watch(self.root,now=self.now)
  self.assertFalse((self.root/'notifications/bingo').exists())
 def test_local_checks_never_fetch_or_settle_results(self):
  f.initialize(self.root,self.now)
  with patch('urllib.request.urlopen',side_effect=AssertionError('network forbidden')), \
       patch('forecast_cycle.fetch_result',side_effect=AssertionError('fetch forbidden')), \
       patch('forecast_service.settle',side_effect=AssertionError('settle forbidden')):
   for seconds in (0,60,121):
    self.assertEqual(f.watch(self.root,self.send,self.now+seconds),[])
   self.result()
   self.assertEqual(len(f.watch(self.root,self.send,self.now+180)),1)
  self.assertFalse((self.root/'notifications/poll.json').exists())
 def test_send_entrypoint_uses_only_local_results(self):
  f.initialize(self.root,self.now);self.result()
  with patch('sys.argv',['forecast_notifications.py','watch','--send','--folder',str(self.root)]), \
       patch.object(f,'telegram_sender',return_value=(-100,self.send)), \
       patch('forecast_cycle.fetch_result',side_effect=AssertionError('fetch forbidden')), \
       patch('urllib.request.urlopen',side_effect=AssertionError('network forbidden')),patch('builtins.print'):
   f.main()
  self.assertEqual(len(self.calls),1)
 def test_ucl_stays_with_dual_source_verifier(self):
  f.initialize(self.root,self.now)
  r=dict(self.r,method='ucl_poisson_elo')
  with patch.object(f,'select',return_value=[r]):
   with patch('forecast_cycle.fetch_result',side_effect=AssertionError('UCL fetched')):
    self.assertEqual(f.watch(self.root,now=self.now),[])
 def test_memory_quote_is_escaped_italic_and_separate(self):
  from chat_features import citation
  row=dict(speaker='User',text='<b>quote</b>',message_id=12)
  text=citation(row,-100123,italic=True)
  self.assertIn('<i>«&lt;b&gt;quote&lt;/b&gt;»</i>',text)
  self.assertIn('<b>User</b>',text);self.assertIn('https://t.me/c/123/12',text)
  self.assertNotIn('<i>',citation(row,-100123))

if __name__=='__main__':unittest.main()
