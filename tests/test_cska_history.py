import unittest,json,copy
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,goal_match_reason
class CSKAHistoryTests(unittest.TestCase):
 def setUp(self):
  d=json.loads((Path(__file__).parent/'fixtures/matchpremier_cska_20261029.json').read_text(encoding='utf-8'))
  self.jobs=d['jobs'];self.clips={c['post_id']:Clip(**c) for c in d['clips']}
 def test_real_clips_match_only_correct_goal(self):
  for number,score in [(30208,[2,1]),(30210,[3,1])]:
   clip=self.clips[number]
   self.assertEqual([j['goal']['score'] for j in self.jobs if not goal_match_reason(clip,j,clip.timestamp+60)],[score])
 def test_crossbar_and_miss_still_rejected(self):
  clip=self.clips[30208];job=self.jobs[2]
  for caption in ['Коваленко отправил в перекладину. Локо один отыграл.',
                  'Коваленко почти отправил под перекладину.',
                  'Коваленко не отправил под перекладину.',
                  'Коваленко отправил под перекладину, но мимо ворот.',
                  'Иванов отправил под перекладину. Локо один отыграл.']:
   self.assertTrue(goal_match_reason(replace(clip,text=caption),job,clip.timestamp+60),caption)
 def test_own_goal_needs_confirmed_type_player_and_timing(self):
  clip=self.clips[30210];job=copy.deepcopy(self.jobs[3])
  for g in job['match_goals']:
   if g['score']==[3,1]:g['kind']='goal'
  job['goal']['kind']='goal'
  self.assertTrue(goal_match_reason(clip,job,clip.timestamp+60))
  for caption in ['Иванов замкнул прострел Аззи. В свои.', 'Джикия не замкнул прострел Аззи. В свои.', 'Джикия почти замкнул прострел Аззи. В свои.']:
   self.assertTrue(goal_match_reason(replace(clip,text=caption),self.jobs[3],clip.timestamp+60))
  late=replace(clip,timestamp=clip.timestamp+3600)
  self.assertTrue(goal_match_reason(late,self.jobs[3],late.timestamp+60))
