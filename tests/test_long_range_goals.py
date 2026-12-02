import copy,json,unittest
from pathlib import Path
from goal_videos import Clip,goal_match_reason
class LongRangeTests(unittest.TestCase):
 def setUp(self):self.job=json.loads((Path(__file__).parent/'fixtures/olus_20261120.json').read_text(encoding='utf-8'))
 def reason(self,text,job=None,delta=258):
  j=job or self.job;c=Clip('matchpremier',30500,j['created']+delta,text,'https://t.me/matchpremier/30500')
  return goal_match_reason(c,j,c.timestamp+100)
 def test_actual_caption(self):self.assertEqual(self.reason('ОЛУСЕГУУУУУУН! ДАЛЬНИМ! КАК КРАСИВО ПОПАЛ!'),'')
 def test_negatives(self):
  for text in ('Олусегун дальним почти попал','Олусегун дальним попал в штангу','Олусегун дальним попал. Гол отменён','Архив. Олусегун дальним попал','Иванов дальним попал'):
   self.assertTrue(self.reason(text),text)
 def test_corroboration_required(self):
  j=copy.deepcopy(self.job);j['goal']['description']='ГОЛ! Олусегун забил с двух метров.'
  self.assertTrue(self.reason('Олусегун дальним красиво попал',j))
  self.assertTrue(self.reason('Олусегун дальним красиво попал',delta=1200))
if __name__=='__main__':unittest.main()
