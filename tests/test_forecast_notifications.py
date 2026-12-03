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
 def test_poll_throttles_and_keeps_failed_job(self):
  f.initialize(self.root,self.now);calls=[]
  def fetch(record):calls.append(record);raise f.FootballError('offline')
  with patch('builtins.print'):
   f.watch(self.root,now=self.now,fetcher=fetch)
   f.watch(self.root,now=self.now+60,fetcher=fetch)
   self.assertEqual(len(calls),1)
   f.watch(self.root,now=self.now+121,fetcher=fetch)
  self.assertEqual(len(calls),2)
 def test_ucl_stays_with_dual_source_verifier(self):
  f.initialize(self.root,self.now)
  r=dict(self.r,method='ucl_poisson_elo')
  with patch.object(f,'select',return_value=[r]):
   f.watch(self.root,now=self.now,fetcher=lambda r:self.fail('UCL fetched'))
 def test_memory_quote_is_escaped_italic_and_separate(self):
  from chat_features import citation
  row=dict(speaker='User',text='<b>quote</b>',message_id=12)
  text=citation(row,-100123,italic=True)
  self.assertIn('<i>«&lt;b&gt;quote&lt;/b&gt;»</i>',text)
  self.assertIn('<b>User</b>',text);self.assertIn('https://t.me/c/123/12',text)
  self.assertNotIn('<i>',citation(row,-100123))

if __name__=='__main__':unittest.main()
