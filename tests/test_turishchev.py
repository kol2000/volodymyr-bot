import unittest,json,copy,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
from broadcast_video_evidence import evidence,candidate
from goal_videos import Clip,GoalVideos
from bot import Store
from live_football import PREFIX
class TurishchevTests(unittest.TestCase):
 def setUp(self):self.j=json.loads((Path(__file__).parent/'fixtures/turishchev_20261121.json').read_text())
 def test_actual_foggy_frames(self):
  frames=['АКР 0 42:12 ОКА 0','АКР 0 42:14 ОКА 0']
  self.assertTrue(evidence(frames,self.j))
  other=copy.deepcopy(self.j);other['goal']['minute']='45+1′'
  self.assertFalse(evidence(frames,other))
 def test_delayed_russian_cup_clip(self):
  self.j['competition']='Кубок России'
  c=Clip('matchpremier',30513,self.j['created']+1500,'Гол с разворота','https://t.me/matchpremier/30513')
  self.assertTrue(candidate(c,self.j,c.timestamp+100))
 def test_modified_goal_identity_is_rejected(self):
  from broadcast_video_evidence import verified_goal_prefix
  self.assertTrue(verified_goal_prefix(self.j))
  modified=copy.deepcopy(self.j)
  modified['goal']['minute']='45+1′'
  self.assertFalse(verified_goal_prefix(modified))
  modified['goal']=copy.deepcopy(modified['match_goals'][1])
  self.assertTrue(verified_goal_prefix(modified))
 def test_two_jobs_have_independent_attempt_timers(self):
  with tempfile.TemporaryDirectory() as folder:
   store=Store(Path(folder)/'bot.sqlite3');store.set('chat_id',-100);store.set(PREFIX+'enabled',True);store.set(PREFIX+'seen:-100',{'m':{'score':[0,2]}})
   c=Clip('matchpremier',30513,self.j['created']+363,'Гол с разворота с самарском тумане. «Факел» – красив.','https://cdn4.telegram-cdn.org/video.mp4')
   now=c.timestamp+100;source=SimpleNamespace(recent=lambda:[c],errors={});download=Mock(return_value=b'video');v=GoalVideos(store,source,download=download,clock=lambda:now)
   with store.db() as db:
    for mid in (55,56):
     j=copy.deepcopy(self.j);j['original']='Гол';j['goal']=copy.deepcopy(j['match_goals'][0 if mid==55 else 1])
     db.execute('INSERT INTO goal_video_jobs VALUES (?,?,?,?,?,?,?)',(-100,mid,'m',j['created'],now+3600,json.dumps(j),'pending'))
   with patch('goal_video_media.compact',side_effect=lambda d:d),patch('broadcast_video_evidence.read_frames',return_value=[]):v.poll(lambda *a:None,lambda c:True)
   self.assertEqual(download.call_count,2)
   self.assertEqual(len(v.visual_checked),2)
if __name__=='__main__':unittest.main()
