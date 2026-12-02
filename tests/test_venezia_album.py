import unittest
from attach_match_album import confirm_caption,AttachError
from goal_videos import named,norm
class VeneziaTests(unittest.TestCase):
 def test_observed_album(self):confirm_caption('İtaliya A seriyası "Yuventus" 4 : 0 "Venesiya" @idmanvideo','Ювентус','Венеция',(4,0))
 def test_shared_goal_alias(self):
  self.assertTrue(named(norm('Yuventus 4:0 Venesiya'),'Венеция'))
  self.assertTrue(named(norm('Juventus 4:0 Venezia'),'Венеция'))
 def test_wrong_team_score_or_order(self):
  for text in ('Yuventus 4:0 Valensiya','Yuventus 3:0 Venesiya','Venesiya 4:0 Yuventus'):
   with self.assertRaises(AttachError):confirm_caption(text,'Ювентус','Венеция',(4,0))
if __name__=='__main__':unittest.main()
