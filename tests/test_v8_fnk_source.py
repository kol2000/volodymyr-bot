import unittest
from datetime import datetime,timezone
from types import SimpleNamespace
from unittest.mock import patch
import football_forecast_v8_single as v8
class SourceTests(unittest.TestCase):
 def setUp(self):
  self.now=datetime(2026,12,4,8,tzinfo=timezone.utc)
  self.match=SimpleNamespace(id='fnk:2026:26010',url='https://football.kulichki.net/trans/2026/26010-Bavarija-Paderborn.htm',checked=self.now.timestamp()-5,status='scheduled',kickoff=self.now.timestamp()+3600,competition='Чемпионат Германии',home='Бавария',away='Падерборн')
 def test_fnk_identity_is_retained_and_enters_calendar_validation(self):
  self.assertTrue(v8.supported_source_match(self.match,self.now))
  with patch.object(v8.mapping_module,'load_mapping',return_value={'Bundesliga':{'бавария':'Bayern','падерборн':'Paderborn'}}),patch.object(v8.readiness,'evaluate',side_effect=RuntimeError('calendar-validation')):
   with self.assertRaisesRegex(RuntimeError,'calendar-validation'):v8.calculate_match(self.match,self.now)
  self.assertEqual(self.match.id,'fnk:2026:26010')
 def test_wrong_id_domain_and_stale_check_rejected(self):
  for field,value in [('id','fnk:2026:26011'),('id','made-up'),('url','https://example.org/trans/2026/26010-Bavarija.htm'),('checked',self.now.timestamp()-901),('checked',self.now.timestamp()+1),('checked',float('nan'))]:
   m=SimpleNamespace(**vars(self.match));setattr(m,field,value)
   self.assertFalse(v8.supported_source_match(m,self.now),(field,value))
 def test_existing_soccer_identity_unchanged(self):
  self.match.id='s365:123';self.assertTrue(v8.supported_source_match(self.match,self.now))

if __name__=='__main__':unittest.main()
