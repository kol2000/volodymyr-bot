import json,time,unittest
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,matches_goal,goal_match_reason
from recover_goal_videos import rotating_targets
DATA=json.loads(Path('tests/fixtures/weekend-nov7-replay.json').read_text())
PAIRS={1202963:30376,1202991:30381,1202995:30382,1203041:30387,1203081:30390,1203094:30391,1203118:30394}
class Weekend(unittest.TestCase):
 def test_real_pairs_and_cross_match(self):
  for mid,pid in PAIRS.items():
   job=next(r['job'] for r in DATA['rows'] if r['message_id']==mid)
   clip=Clip(**next(p for p in DATA['clips'] if p['channel']=='matchpremier' and p['post_id']==pid))
   with self.subTest(mid=mid):
    self.assertTrue(matches_goal(clip,job,time.time()),goal_match_reason(clip,job,time.time()))
    others=[r for r in DATA['rows'] if r['message_id']!=mid and matches_goal(clip,r['job'],time.time())]
    self.assertEqual([],others)
    for prefix in ('Вчера. ','Отменён. ','Обзор. ','Почти забил. '):
     self.assertFalse(matches_goal(replace(clip,text=prefix+clip.text),job,time.time()))
    self.assertFalse(matches_goal(replace(clip,timestamp=clip.timestamp+86400),job,time.time()+86400))
 def test_cancelled_azerbaijani_goal(self):
  row=next(r for r in DATA['rows'] if r['message_id']==1202688)
  clip=Clip(**next(p for p in DATA['clips'] if p['channel']=='idmanvideo' and p['post_id']==7644))
  self.assertEqual('cancelled_or_compilation',goal_match_reason(clip,row['job'],time.time()))
 def test_rotation_no_starvation(self):
  rows=[(0,i) for i in range(1,62)]
  first=rotating_targets(rows,0);second=rotating_targets(rows,first[-1][1]);third=rotating_targets(rows,second[-1][1])
  self.assertEqual(set(range(1,62)),{r[1] for r in first+second+third})
  self.assertEqual([],rotating_targets([],0))

 def test_idman_aliases(self):
  for mid,pid in [(1202713,7646),(1202749,7656),(1202758,7658),(1202760,7660),(1202996,7678),(1203029,7684),(1203047,7686)]:
   job=next(r['job'] for r in DATA['rows'] if r['message_id']==mid)
   clip=Clip(**next(p for p in DATA['clips'] if p['channel']=='idmanvideo' and p['post_id']==pid))
   with self.subTest(mid=mid):
    self.assertTrue(matches_goal(clip,job,time.time()),goal_match_reason(clip,job,time.time()))
    self.assertEqual([mid],[r['message_id'] for r in DATA['rows'] if matches_goal(clip,r['job'],time.time())])
