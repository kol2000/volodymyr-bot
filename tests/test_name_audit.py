import unittest
from football_name_audit import team_pairs,report_caption
from unittest.mock import patch
class NameAuditTests(unittest.TestCase):
 def test_quotes(self):
  self.assertEqual(list(team_pairs('Liqa “Everton” 3 : 1 “Koventri Siti”\n@idmanvideo')),[('Everton','Koventri Siti')])
 def test_unknown_is_logged_once(self):
  report_caption.cache_clear()
  with self.assertLogs('volodymyr',level='WARNING') as logs:
   report_caption('Unseenclub 1:0 Everton','https://t.me/idmanvideo/1')
   report_caption('Unseenclub 1:0 Everton','https://t.me/idmanvideo/1')
  self.assertEqual(len(logs.output),1)
 def test_known_does_not_warn(self):
  report_caption.cache_clear()
  with patch('football_name_audit.logging.getLogger') as log:
   report_caption('Sanderlend 1:0 Koventri Siti','https://t.me/idmanvideo/2')
  log.assert_not_called()
