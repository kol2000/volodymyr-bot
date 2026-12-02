import unittest,json,copy
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,matches_goal
class ParticipantError(unittest.TestCase):
 def setUp(self):
  d=json.loads((Path(__file__).parent/'fixtures/borisko-goal.json').read_text())
  self.jobs=d['jobs'];self.clip=Clip(**d['clips'][0]);self.job=next(j for j in self.jobs if j['goal']['score']==[2,1])
 def test_real_only_2_1(self):
  self.assertEqual([j['goal']['score'] for j in self.jobs if matches_goal(self.clip,j,self.clip.timestamp+90)],[[2,1]])
 def test_wrong_name_archive_non_goal(self):
  for text in [self.clip.text.replace('БОРИСКО','ЛУНЕВ'),'Повтор. '+self.clip.text,'Сейв! '+self.clip.text,'Гол отменён. '+self.clip.text]:
   self.assertFalse(matches_goal(replace(self.clip,text=text),self.job,self.clip.timestamp+90))
 def test_missing_and_competing_context(self):
  j=copy.deepcopy(self.job);j['match_goals']=[]
  self.assertFalse(matches_goal(self.clip,j,self.clip.timestamp+90))
  j=copy.deepcopy(self.job);g=dict(j['goal'],score=[3,1],minute='41′');j['match_goals'].append(g);j['match_score']=[3,1]
  c=replace(self.clip,timestamp=self.job['created']+120)
  self.assertFalse(matches_goal(c,j,c.timestamp+90))
 def test_no_named_error_in_source(self):
  j=copy.deepcopy(self.job)
  for g in j['match_goals']:g['description']='Бориско был в воротах. Гол забил Батчи.'
  self.assertFalse(matches_goal(self.clip,j,self.clip.timestamp+90))
 def test_old_clip_rejected(self):
  c=replace(self.clip,timestamp=self.job['created']+901)
  self.assertFalse(matches_goal(c,self.job,c.timestamp+90))
