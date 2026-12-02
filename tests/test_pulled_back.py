import unittest,json,copy
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,matches_goal
class PulledBack(unittest.TestCase):
 def setUp(self):
  d=json.loads((Path(__file__).parent/'fixtures/auto-audit-nov7.json').read_text())
  self.jobs=[r['job'] for r in d['jobs']];self.job=next(r['job'] for r in d['jobs'] if r['id']==1202769)
  self.clip=Clip(**next(c for c in d['clips'] if c['post_id']==30368))
 def test_actual_only_glebov(self):
  self.assertEqual([j['goal']['player'] for j in self.jobs if matches_goal(self.clip,j,self.clip.timestamp+90)],['Кирилл Глебов'])
 def test_wrong_team_scorer_and_negative(self):
  for text in [self.clip.text.replace('Глебов','Кисляк'),self.clip.text.replace('ЦСКА','Краснодара'),'Глебов не отыграл один. ЦСКА.','Глебов мог отыграть один. ЦСКА.','Повтор. '+self.clip.text]:
   self.assertFalse(matches_goal(replace(self.clip,text=text),self.job,self.clip.timestamp+90),text)
 def test_other_positive_wording(self):
  self.assertTrue(matches_goal(replace(self.clip,text='Глебов сократил отставание ЦСКА.'),self.job,self.clip.timestamp+90))
 def test_late(self):
  c=replace(self.clip,timestamp=self.job['created']+1801)
  self.assertFalse(matches_goal(c,self.job,c.timestamp+90))
