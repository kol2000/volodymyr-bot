import json,sqlite3,time,unittest
from types import SimpleNamespace
from attach_goal_video import check_cancelled,AttachError
from recover_goal_videos import eligible
class CancelledRecovery(unittest.TestCase):
 def test_fresh_finished_goal_required_for_early_cancelled(self):
  goal=dict(score=[1,0],minute='24′',player='Игрок')
  db=sqlite3.connect(':memory:');db.execute('create table goal_video_jobs(chat_id,message_id,match_id,expires,payload,status)')
  db.execute('insert into goal_video_jobs values(1,2,3,?,?,?)',(time.time()+3600,json.dumps(dict(goal=goal,competition='Лига наций')),'cancelled'))
  match=SimpleNamespace(id=3,status='finished',competition='Лига наций',goals=[SimpleNamespace(**goal)])
  check_cancelled(db,1,2,match,dict(goal=goal))
  for state,goals in [('live',match.goals),('finished',[])]:
   match.status=state;match.goals=goals
   with self.assertRaises(AttachError):check_cancelled(db,1,2,match,dict(goal=goal))
 def test_expired_cancelled_waiting_is_revisited(self):
  now=time.time();row=(1,2,3,now-8000,now-800,'{}','cancelled')
  self.assertTrue(eligible(row,'waiting',now))
  self.assertFalse(eligible((*row[:6],'uncertain'),'waiting',now))
  self.assertFalse(eligible((*row[:4],now+800,*row[5:]),'waiting',now))
