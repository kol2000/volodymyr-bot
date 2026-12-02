import unittest,json,time,copy
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,matches_goal,goal_match_reason
D=json.loads(Path('tests/fixtures/national-nov13-replay.json').read_text())
PAIRS={1203625:('matchpremier',30439),1203666:('idmanvideo',7719),1203667:('idmanvideo',7720),1203678:('idmanvideo',7723),1203679:('idmanvideo',7724),1203680:('idmanvideo',7725),1203682:('idmanvideo',7726)}
class Nationals(unittest.TestCase):
 def test_historical_pairs(self):
  for mid,(channel,pid) in PAIRS.items():
   j=next(r['job'] for r in D['rows'] if r['message_id']==mid);p=Clip(**next(p for p in D['clips'] if p['channel']==channel and p['post_id']==pid))
   with self.subTest(mid=mid):
    self.assertTrue(matches_goal(p,j,time.time()),goal_match_reason(p,j,time.time()))
    self.assertEqual([mid],[r['message_id'] for r in D['rows'] if matches_goal(p,r['job'],time.time())])
 def test_cancelled_spanish_goal(self):
  p=Clip(**next(p for p in D['clips'] if p['channel']=='idmanvideo' and p['post_id']==7722))
  for r in D['rows']:self.assertFalse(matches_goal(p,r['job'],time.time()))
 def test_winner_guard(self):
  p=Clip(**next(p for p in D['clips'] if p['post_id']==30439));j=next(r['job'] for r in D['rows'] if r['message_id']==1203625)
  for text in ('Вчера. '+p.text,'Почти '+p.text,p.text.replace('Миранчука','Комличенко')):
   self.assertFalse(matches_goal(replace(p,text=text),j,time.time()))
  for change in ({'match_score':[3,3]},{'competition':'Чемпионат Англии'},{'match_goals':j['match_goals'][1:]}):
   self.assertFalse(matches_goal(p,dict(j,**change),time.time()))
  self.assertFalse(matches_goal(replace(p,timestamp=j['created']+7201),j,time.time()+7201))

 def test_all_country_aliases(self):
  from national_team_names import NATIONAL_NAMES
  from goal_videos import named,norm
  for country,aliases in NATIONAL_NAMES.items():
   for alias in aliases:
    with self.subTest(country=country,alias=alias):self.assertTrue(named(norm(alias+' 1:0'),country))
 def test_distinct_countries(self):
  from goal_videos import named,norm
  for caption,wrong in [('Şimali İrlandiya 1:0 Fransa','ирландия'),('İsveçrə 1:0 İtaliya','швеция'),('Sloveniya 1:0 Fransa','словакия')]:
   self.assertFalse(named(norm(caption),wrong))
