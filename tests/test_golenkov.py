import unittest,json,copy
from pathlib import Path
from goal_videos import Clip,goal_match_reason
from broadcast_video_evidence import evidence
class GolenkovTests(unittest.TestCase):
 def setUp(self):self.job=json.loads((Path(__file__).parent/'fixtures/golenkov_20261121.json').read_text())
 def reason(self,text):
  c=Clip('matchpremier',30511,self.job['created']+210,text,'https://t.me/matchpremier/30511')
  return goal_match_reason(c,self.job,c.timestamp+100)
 def test_actual(self):self.assertEqual(self.reason('Угловые «Балтики» – серьезная сила. Второй вбил Голенков.'),'')
 def test_wrong_ordinal_and_scorer(self):
  for caption in ('Третий вбил Голенков.','Второй вбил Иванов.','Второй почти вбил Голенков.','Второй вбил Голенков. Гол отменён.'):
   self.assertTrue(self.reason(caption),caption)
 def test_actual_ocr_variants(self):
  self.assertTrue(evidence(['BR Oe OPE oF. Mr\ns:64:28 BAA № =','ОРЕ 0 ap\npie 64:35 БАЛ 1 URS -'],self.job))
  self.assertFalse(evidence(['КРА 0 64:28 ВАА 1','КРА 0 64:35 БАЛ 1'],self.job))
if __name__=='__main__':unittest.main()
