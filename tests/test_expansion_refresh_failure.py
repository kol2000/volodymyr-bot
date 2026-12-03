import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
import football_expansion_data as data


class RefreshFailureTests(unittest.TestCase):
    def test_denial_keeps_previous_snapshot_and_reports_http_status(self):
        with TemporaryDirectory() as temp:
            root=Path(temp);(root/'latest').write_text('previous')
            error=HTTPError('https://example.org',403,'Forbidden',{},None)
            with patch.object(data,'fetch',side_effect=error):
                with self.assertRaisesRegex(ValueError,r'HTTP=\[403\].*previous snapshot preserved'):
                    data.collect(root,start=2026,end=2026)
            self.assertEqual((root/'latest').read_text(),'previous')
            self.assertFalse((root/'snapshots').exists())
