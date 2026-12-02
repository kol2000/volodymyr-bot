"""Regression for immutable UCL bridge results; never touches production state."""
import json,tempfile,unittest
from pathlib import Path
from football_ucl_settlement_v33 import check_existing
class SettlementConflictTests(unittest.TestCase):
 def test_identical_draw_and_every_conflicting_field(self):
  expected=dict(match_id='s365:2549416',competition='Лига чемпионов УЕФА',score_90=[0,0],actual=1,forecast_sha256='a'*64,source='UEFA+ESPN test',sqlite_fixture_id=23,verification='UEFA+ESPN')
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'result.json';p.write_text(json.dumps(expected),encoding='utf-8');original=p.read_bytes()
   check_existing(p,expected)
   for field,value in [('score_90',[1,0]),('forecast_sha256','b'*64),('sqlite_fixture_id',24),('verification','Soccer365'),('actual',0),('match_id','s365:999'),('source','Unknown'),('competition','Лига Европы УЕФА')]:
    with self.subTest(field=field),self.assertRaises(ValueError):check_existing(p,dict(expected,**{field:value}))
    self.assertEqual(p.read_bytes(),original)
 def test_missing_field_rejected(self):
  expected=dict(match_id='x',competition='UCL',score_90=[0,0],actual=1,forecast_sha256='a'*64,source='test',sqlite_fixture_id=1,verification='UEFA+ESPN')
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'result.json';p.write_text(json.dumps({k:v for k,v in expected.items() if k!='verification'}))
   with self.assertRaises(ValueError):check_existing(p,expected)
