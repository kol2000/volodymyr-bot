import sys,json,copy,unittest
from pathlib import Path

from goal_videos import Clip,goal_match_reason
job=json.loads((Path(__file__).parent/'fixtures'/'suleymanov_20261120.json').read_text())
class HeadedTests(unittest.TestCase):
 def reason(self,text,j=None,delta=164):
  j=j or job;c=Clip('matchpremier',30502,j['created']+delta,text,'https://t.me/matchpremier/30502')
  return goal_match_reason(c,j,c.timestamp+300)
 def test_confirmed(self):
  for action in ('кивнул головой','замкнул головой','подрезал сферу макушкой'):
   self.assertEqual(self.reason('Сулейманов '+action+' с одиннадцати метров. Нормально так.'),'')
 def test_negatives(self):
  for t in ('Другой футболист кивнул головой с одиннадцати метров.','Сулейманов кивнул головой мимо.','Сулейманов почти замкнул головой.','Сулейманов кивнул головой. Гол отменён.','Архив: Сулейманов кивнул головой.','Сулейманов кивнул головой. Повтор прошлого гола.'):
   self.assertTrue(self.reason(t),t)
 def test_context_required(self):
  for mutation in ('description','repeat','incomplete','time'):
   j=copy.deepcopy(job)
   if mutation=='description':j['goal']['description']='ГОЛ! Сулейманов забил ударом ногой.'
   if mutation=='repeat':j['match_goals'][0]['player']=j['goal']['player']
   if mutation=='incomplete':j['match_goals']=j['match_goals'][1:]
   self.assertTrue(self.reason('Сулейманов кивнул головой с одиннадцати метров.',j,1200 if mutation=='time' else 164),mutation)
if __name__ == '__main__':
 unittest.main()
