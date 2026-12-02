import unittest,json
from pathlib import Path
from goal_videos import named,norm
from national_team_names import NATIONAL_NAMES
from football_club_names import build_index
class ExpandedNames(unittest.TestCase):
 def test_countries(self):
  self.assertGreaterEqual(len(NATIONAL_NAMES),250)
  for ru,az in [('бурунди','Burundi'),('ботсвана','Botsvana'),('эритрея','Eritreya'),('сейшельские острова','Seyşel adaları')]:
   if ru not in NATIONAL_NAMES:continue
   self.assertTrue(named(norm(az),ru),(ru,az))
 def test_channel_clubs(self):
  for ru,az in [('Сандерленд','Sanderlend'),('Ковентри Сити','Koventri Siti'),('Венеция','Venesiya'),('Бешикташ','Beşiktaş'),('Фенербахче','Fənərbağça'),('Борнмут','Bornmut'),('Лечче','Leççe')]:
   self.assertTrue(named(norm(az),ru),(ru,az))
 def test_different_countries(self):
  for a,b in [('ирландия','Şimali İrlandiya'),('нигер','Nigeriya'),('гвинея','Ekvatorial Qvineya')]:
   self.assertFalse(named(norm(b),a),(a,b))
 def test_suffix_collision(self):
  rows=[dict(id=1,ru='Один',az='Example PFK'),dict(id=2,ru='Другой',az='Example FK')]
  self.assertNotIn(norm('Example'),build_index(rows,norm))
