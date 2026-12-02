import unittest
from pathlib import Path
from kulichki_football import parse_broadcast
from test_kulichki_football import broadcast,parse_home,home

class PreviewRegressionTests(unittest.TestCase):
 def test_actual_rubin_preview(self):
  html=(Path(__file__).parent/'fixtures/rubin_preview_20261031.html').read_text()
  selected=dict(id='fnk:2026:25822',home='Рубин',away='Факел',clock='15:15',competition='Премьер-лига, 13-й тур',url='https://football.kulichki.net/trans/2026/25822-Rubin-Fakel-online-translyaciyu-matcha-smotret.htm')
  m=parse_broadcast(html,selected)
  self.assertEqual(m.status,'scheduled');self.assertIsNone(m.home_score);self.assertEqual(m.cancellations,())
 def test_untimed_recap_cannot_start_match_or_cancel_current_goal(self):
  for icon in ('','<img src="/trans/0.gif">'):
   recap=f'<tr><td>-</td><td>{icon}</td><td>В прошлой игре гол был отменён из-за офсайда.</td></tr>'
   m=parse_broadcast(broadcast().replace('<table id="table15">','<table id="table15">'+recap),parse_home(home())[0])
   self.assertEqual(m.status,'scheduled');self.assertEqual(m.cancellations,())
  recap='<tr><td>-</td><td><img src="/trans/0.gif"></td><td>В прошлой игре гол был отменён из-за офсайда.</td></tr>'
  m=parse_broadcast(broadcast('live').replace('</table>', '</table>',1).replace('<table id="table15">','<table id="table15">'+recap),parse_home(home())[0])
  self.assertEqual(m.status,'live');self.assertEqual(m.cancellations,())
