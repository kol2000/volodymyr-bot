import copy,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from goal_videos import Clip,GoalVideos
from broadcast_video_evidence import candidate,evidence
from bot import Store
from live_football import PREFIX
J=json.loads((Path(__file__).parent/'fixtures/orenburg_20261121.json').read_text())
OCR=['ОРЕ 0\n12:18 БАЛ 0','OPE 0\n12:21 БАЛ 0']
class VisualTests(unittest.TestCase):
 def setUp(self):
  self.j=copy.deepcopy(J);self.j['original']='Оренбург — Балтика 0:1';self.c=Clip('matchpremier',30508,self.j['created']+427,'Немного пинбола вам в ленту.','https://cdn4.telegram-cdn.org/video.mp4');self.now=self.c.timestamp+90
 def test_candidate_and_frames(self):
  self.assertTrue(candidate(self.c,self.j,self.now));self.assertTrue(evidence(OCR,self.j))
 def test_ambiguous_caption_requires_visual_resolution(self):
  with patch('goal_videos.goal_match_reason',return_value='ambiguous_narrative_goal'):
   self.assertTrue(candidate(self.c,self.j,self.now))
   self.assertFalse(evidence(['ОРЕ 0 42:18 БАЛ 0','ОРЕ 0 42:21 БАЛ 0'],self.j))
 def test_makhachkala_hyphens_and_lost_clock_colon(self):
  from broadcast_video_evidence import aliases
  for name in ('Динамо-Махачкала','Динамо Махачкала','Динамо–Махачкала'):
   self.assertEqual(aliases(name),aliases('динамо махачкала'))
  self.assertNotEqual(aliases('Динамо Москва'),aliases('Динамо-Махачкала'))
  self.j.update(home='Динамо-Махачкала',away='Крылья Советов')
  self.j['goal']['minute']='25′'
  self.assertTrue(evidence(['ДМХ 1 2436 КС 1','AMX 1 24:44 KC 1'],self.j))
  self.assertFalse(evidence(['ДМХ 1 2436 КС 1 24:44'],self.j))
  self.assertFalse(evidence(['ДМХ 1 2336 КС 1','AMX 1 23:44 KC 1'],self.j))
 def test_wrong_clock_teams_order_and_single_frame(self):
  for frames in ([OCR[0]],['ОРЕ 0 22:18 БАЛ 0','ОРЕ 0 22:21 БАЛ 0'],['БАЛ 0 12:18 ОРЕ 0','БАЛ 0 12:21 ОРЕ 0'],['КРА 0 12:18 ЦСКА 0','КРА 0 12:21 ЦСКА 0']):self.assertFalse(evidence(frames,self.j))
 def test_exclusions_and_late_upload(self):
  from dataclasses import replace
  for caption in ('интервью в Оренбурге','почти забил','гол отменён','повтор вчерашнего гола'):
   self.assertFalse(candidate(replace(self.c,text=caption),self.j,self.now))
  self.assertFalse(candidate(replace(self.c,timestamp=self.j['created']+1801),self.j,self.now+1000))
 def run_worker(self,two=False):
  with tempfile.TemporaryDirectory() as d:
   store=Store(Path(d)/'bot.sqlite3');store.set('chat_id',-100);store.set(PREFIX+'enabled',True);store.set(PREFIX+'seen:-100',{'m':{'score':[0,1]}})
   clips=[self.c]
   if two:
    from dataclasses import replace
    clips.append(replace(self.c,post_id=30510))
   source=SimpleNamespace(recent=lambda:clips,errors={})
   v=GoalVideos(store,source,download=lambda u:b'video',clock=lambda:self.now)
   with store.db() as db:db.execute('INSERT INTO goal_video_jobs VALUES (?,?,?,?,?,?,?)',(-100,55,'m',self.j['created'],self.now+3600,json.dumps(self.j),'pending'))
   edits=[]
   with patch('goal_video_media.compact',side_effect=lambda d:d),patch('broadcast_video_evidence.read_frames',return_value=OCR):
    v.poll(lambda *args:edits.append(args),lambda c:True)
   return edits
 def test_worker_attaches_anonymous_video(self):self.assertEqual(len(self.run_worker()),1)
 def test_two_matching_clips_are_ambiguous(self):self.assertEqual(self.run_worker(True),[])
if __name__=='__main__':unittest.main()
