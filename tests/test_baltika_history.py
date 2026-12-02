import json,unittest,copy
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,goal_match_reason,GoalVideos
import test_goal_videos as fixtures
class BaltikaHistoryTests(unittest.TestCase):
 def setUp(self):
  d=json.loads((Path(__file__).parent/'fixtures/matchpremier_baltika_20261029.json').read_text(encoding='utf-8'))
  self.job=d['jobs'][0];self.clip=Clip(**d['clips'][0])
 def test_real_caption(self):self.assertEqual(goal_match_reason(self.clip,self.job,self.clip.timestamp+60),'')
 def test_wrong_scorer_team_future_or_miss_rejected(self):
  for text in ['Вега выкатил на Иванова. Первый мяч Дани за Зенит.',
               'Вега выкатил на Кондакова. Первый мяч Дани за Спартак.',
               'Ждем первый мяч Кондакова за Зенит.',
               'Кондаков почти забил первый мяч за Зенит.']:
   self.assertTrue(goal_match_reason(replace(self.clip,text=text),self.job,self.clip.timestamp+60),text)
class MandatoryScanTests(unittest.TestCase):
 setUp=fixtures.VideoFixture.setUp
 tearDown=fixtures.VideoFixture.tearDown
 queue=fixtures.VideoFixture.queue
 poll=fixtures.VideoFixture.poll
 def test_later_video_is_found_even_after_previous_final_marker(self):
  self.queue();self.source.recent=lambda:[]
  found=[];calls=[]
  self.source.history=lambda:calls.append(1) or found
  self.now[0]+=91;self.poll()
  with self.store.db() as db:db.execute('UPDATE goal_video_diagnostics SET final_checked=1')
  self.now[0]+=61;found.append(self.clip);self.poll()
  self.assertEqual(len(calls),2);self.assertEqual(len(self.edits),1)
