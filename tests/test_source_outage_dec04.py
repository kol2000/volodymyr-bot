import copy,json,tempfile,unittest,urllib.error
from pathlib import Path
from datetime import datetime
from unittest.mock import Mock,patch
from types import SimpleNamespace
import soccer365_football as s
import soccer365_cooldown as gate
import kulichki_football as k
import attach_match_album as album
from live_football import Match,FootballError,MOSCOW
from goal_videos import named,norm

NOW=datetime(2026,12,4,1,30,tzinfo=MOSCOW).timestamp()
class SourceOutageTests(unittest.TestCase):
 def test_primary_fallback_is_read_only(self):
  primary=SimpleNamespace(prediction_matches=Mock(return_value=['verified']))
  source=s.SupplementedScoreboard(primary=primary,fetcher=Mock(side_effect=FootballError('soccer365_captcha_required')))
  self.assertEqual(source.prediction_matches(datetime.fromtimestamp(NOW,MOSCOW).date(),'pair'),['verified'])
  self.assertEqual(source.matches,{});self.assertEqual(source.selected,[])
 def test_both_unavailable_not_empty_calendar(self):
  primary=SimpleNamespace(prediction_matches=Mock(side_effect=FootballError('fnk_offline')))
  source=s.SupplementedScoreboard(primary=primary,fetcher=Mock(side_effect=FootballError('soccer365_captcha_required')))
  with self.assertRaisesRegex(FootballError,'captcha_required'):source.prediction_matches(datetime.fromtimestamp(NOW,MOSCOW).date())
 def test_fnk_validates_day_and_preserves_monitoring(self):
  m=Match('fnk:1','Премьер-лига, 17-й тур.','Динамо-Махачкала','Крылья Советов',NOW+18*3600,'scheduled','',None,None,'https://football.kulichki.net/trans/2026/test.htm')
  row=dict(id=m.id,competition=m.competition,home=m.home,away=m.away,url=m.url,clock='19:30')
  source=k.KulichkiScoreboard(fetch=Mock(return_value='page'),clock=lambda:NOW)
  with patch.object(k,'fetch_daily_selection',return_value=[row]),patch.object(k,'parse_broadcast',return_value=m):
   self.assertEqual(len(source.prediction_matches(datetime.fromtimestamp(NOW,MOSCOW).date(),'Динамо-Махачкала')),1)
   from football_forecast_router import supported
   self.assertTrue(supported(source.prediction_matches(datetime.fromtimestamp(NOW,MOSCOW).date(),'Динамо-Махачкала')[0]))
   self.assertEqual(source.prediction_matches(datetime.fromtimestamp(NOW-86400,MOSCOW).date(),'Динамо-Махачкала'),[])
   self.assertEqual(source.matches,{});self.assertEqual(source.cache,{})
 def test_captcha_pause_is_shared_and_expires(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(gate,'FILE',Path(tmp)/'pause.json'),patch.object(gate.time,'time',return_value=NOW):
   gate.remember({'X-Captcha':'required','Retry-After':'3600'})
   with self.assertRaisesRegex(FootballError,'captcha_required_cooldown'):gate.check()
   with patch.object(gate.time,'time',return_value=NOW+3601):gate.check()
 def test_http_error_records_reason_and_next_request_does_not_connect(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(gate,'FILE',Path(tmp)/'pause.json'):
   error=urllib.error.HTTPError(s.BASE+'/online/',503,'blocked',{'X-Captcha':'required','Retry-After':'3600'},None)
   with patch.object(s.urllib.request,'urlopen',side_effect=error) as call:
    with self.assertRaisesRegex(FootballError,'captcha_required'):s.fetch(s.BASE+'/online/')
    with self.assertRaisesRegex(FootballError,'cooldown'):s.fetch(s.BASE+'/online/')
    self.assertEqual(call.call_count,1)
 def test_plain_error_not_a_captcha_pause(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(gate,'FILE',Path(tmp)/'pause.json'):
   self.assertIsNone(gate.remember({}));self.assertFalse(gate.FILE.exists())
 def test_pause_is_explicit_in_health_even_when_no_service_failed(self):
  import health_monitor as h
  import time
  def command(*args):
   if 'ExecMainExitTimestampMonotonic' in args:return str(int(time.monotonic()*1e6))
   if 'Result' in args:return 'success'
   return ''
  with tempfile.TemporaryDirectory() as tmp,patch.object(gate,'FILE',Path(tmp)/'pause.json'),patch.object(h,'unit',return_value='active'),patch.object(h,'command',side_effect=command):
   gate.remember({'X-Captcha':'required','Retry-After':'3600'})
   value=h.forecasts()
   self.assertEqual(value['status'],'warn');self.assertIn('Soccer365 требует капчу',value['detail'])
   self.assertIn('Полнота данных не подтверждена',value['detail'])
   gate.FILE.unlink()
   self.assertEqual(h.forecasts()['status'],'ok')

class TottenhamAlbumTests(unittest.TestCase):
 def test_abbreviated_az_names_and_no_wrong_opponent(self):
  album.confirm_caption('Tottenhem 1:1 Fulhem','Тоттенхэм Хотспур','Фулхэм',(1,1))
  self.assertTrue(named(norm('Tottenhem 0:1 Fulhem'),'Тоттенхэм Хотспур'))
  with self.assertRaises(album.AttachError):album.confirm_caption('Tottenhem 1:1 Fulhem','Тоттенхэм Хотспур','Челси',(1,1))
  with self.assertRaises(album.AttachError):album.confirm_caption('Tottenhem 1:1 Fulhem','Фулхэм','Тоттенхэм Хотспур',(1,1))
 def fixture(self):
  r=dict(id='s365:123',competition='Чемпионат Англии',home='Тоттенхэм Хотспур',away='Фулхэм',kickoff=NOW-3*3600,status='finished',label='Завершен',home_score=1,away_score=1,url=s.BASE+'/games/123/',checked=NOW-600)
  return r,[(7,NOW-700,'🏁 Матч завершён\nТоттенхэм Хотспур — Фулхэм · 1:1')]
 def test_published_recent_final_survives_network_outage(self):
  r,posts=self.fixture()
  with patch.object(album,'read_history',return_value=([r],posts,{})):
   self.assertEqual(album.retained_final(r,now=NOW).status,'finished')
 def test_no_inferred_final_or_stale_snapshot(self):
  for field,value in [('status','live'),('checked',NOW-7*3600),('home_score',None)]:
   r,posts=self.fixture();r[field]=value
   with patch.object(album,'read_history',return_value=([r],posts,{})),self.assertRaises(album.AttachError):album.retained_final(r,now=NOW)
 def test_changed_result_or_missing_post_rejected(self):
  r,posts=self.fixture();changed=dict(r,home_score=2)
  for rows,bodies in [([changed],posts),([r],[]),([r,r],posts)]:
   with patch.object(album,'read_history',return_value=(rows,bodies,{})),self.assertRaises(album.AttachError):album.retained_final(r,now=NOW)

if __name__=='__main__':unittest.main()
