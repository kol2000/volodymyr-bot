import sys,unittest,json
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parent))
import soccer365_football as s
from live_football import MOSCOW,FootballError
from test_soccer365 import Memory,match_html
FIX=Path(__file__).parent/'fixtures'/'soccer365_20261117'
class HistoryTests(unittest.TestCase):
 def test_all_eight_nations_finals_and_goals(self):
  rows=[r for r in s.listing((FIX/'online.html').read_text()) if 'Лига наций' in r['competition']]
  self.assertEqual(len(rows),8)
  goals=0
  for r in rows:
   m=s.broadcast((FIX/(r['id'].replace(':','_')+'.html')).read_text(),r)
   self.assertEqual(m.status,'finished');self.assertEqual(len(m.goals),m.home_score+m.away_score)
   self.assertEqual(datetime.fromtimestamp(m.kickoff,MOSCOW).strftime('%Y-%m-%d %H:%M'),'2026-11-17 22:45')
   goals+=len(m.goals)
  self.assertEqual(goals,23)
 def test_no_youth_and_no_first_league(self):
  rows=s.listing((FIX/'online.html').read_text());self.assertEqual(len(rows),26)
  self.assertFalse(any('U1' in r['home'] or 'U2' in r['home'] or 'Первая лига' in r['competition'] for r in rows))
 def test_merge_russia_once_and_restart(self):
  rows=s.listing((FIX/'online.html').read_text());now=datetime(2026,11,18,3,tzinfo=MOSCOW).timestamp();store=Memory()
  def fetch(url):
   if url==s.BASE+'/online/':return (FIX/'online.html').read_text()
   r=next(r for r in rows if r['url']==url);return (FIX/(r['id'].replace(':','_')+'.html')).read_text()
  import dataclasses
  r=next(r for r in rows if r['home']=='Россия');m=dataclasses.replace(s.broadcast(fetch(r['url']),r),id='fnk:russia',source='Футбол на Куличках')
  primary=SimpleNamespace(day=lambda day:([m],now))
  for _ in range(2):
   board=s.SupplementedScoreboard(store,clock=lambda:now,primary=primary,fetcher=fetch)
   matches,_=board.day(datetime(2026,11,17).date())
   self.assertEqual(len(matches),22);self.assertEqual(sum(m.home=='Россия' for m in matches),1)
 def test_timestamp_absent_or_ambiguous_not_guessed(self):
  r=s.listing((FIX/'online.html').read_text())[0];h=(FIX/(r['id'].replace(':','_')+'.html')).read_text()
  import re
  for broken in (re.sub(r'var game_start\s*=\s*\d+;', '',h),h+'<script>var game_start = 1794944700;</script>'):
   with self.assertRaises(FootballError):s.broadcast(broken,r)
if __name__=='__main__':
 suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(HistoryTests)])
 for n in ('test_soccer365.SoccerTests','test_midnight_football.MidnightTests','test_football_policy.TournamentPolicyTests'):suite.addTests(unittest.defaultTestLoader.loadTestsFromName(n))
 r=unittest.TextTestRunner().run(suite);sys.exit(not r.wasSuccessful())
