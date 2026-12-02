import unittest,json
from pathlib import Path
from goal_videos import Clip,goal_match_reason
from broadcast_video_evidence import candidate
from goal_caption_language import goal_evidence_text
class CordobaTests(unittest.TestCase):
 def setUp(self):self.j=json.loads((Path(__file__).parent/'fixtures/cordoba_20261122.json').read_text())
 def clip(self,text):return Clip('matchpremier',30534,self.j['created']+128,text,'https://t.me/matchpremier/30534')
 def test_actual_caption(self):
  c=self.clip('КОРДОБА ЗАБИЛ «ДИНАМО» ОЧЕНЬ БЫСТРО! НА ГРАНИ ОФСАЙДА!')
  self.assertEqual(goal_match_reason(c,self.j,c.timestamp+100),'');self.assertTrue(candidate(c,self.j,c.timestamp+100))
 def test_explicit_cancellation_still_blocks(self):
  for text in ('Кордоба забил на грани офсайда. Гол отменён.','Кордоба забил но офсайд.','Кордоба забил на грани офсайда. После VAR не засчитан — офсайд.'):
   c=self.clip(text);self.assertTrue(goal_match_reason(c,self.j,c.timestamp+100));self.assertFalse(candidate(c,self.j,c.timestamp+100))
 def test_other_team_and_scorer_do_not_match(self):
  c=self.clip('Иванов забил Зениту на грани офсайда')
  self.assertTrue(goal_match_reason(c,self.j,c.timestamp+100))
 def test_original_caption_is_preserved(self):
  c=self.clip('На грани офсайда!');goal_evidence_text(c.text);self.assertEqual(c.text,'На грани офсайда!')
if __name__=='__main__':unittest.main()
