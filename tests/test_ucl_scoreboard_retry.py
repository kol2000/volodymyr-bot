import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError
import football_ucl_results_v22 as results


class ScoreboardTests(unittest.TestCase):
    def test_secondary(self):
        response=MagicMock()
        response.__enter__.return_value=response
        response.status=200
        response.geturl.return_value=results.v20.ESPN_BASE.replace('site.api.', 'site.web.api.')
        response.read.return_value=b'{"events":[]}'
        endpoints=[]
        with patch('urllib.request.urlopen',side_effect=[HTTPError('',403,'',{},None),response]) as fetch:
            docs,hashes=results.get_espn(['2026-12-09'],endpoints=endpoints)
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(endpoints,[response.geturl.return_value])
            self.assertEqual(docs,[{'events':[]}])
            self.assertEqual(len(hashes[0]),64)

    def test_rate_limit(self):
        with patch('urllib.request.urlopen',side_effect=HTTPError('',429,'',{},None)) as fetch:
            with self.assertRaises(HTTPError):results.get_espn(['2026-12-09'])
            fetch.assert_called_once()
