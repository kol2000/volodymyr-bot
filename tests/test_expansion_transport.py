import io,json,unittest
import hashlib
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
import football_expansion_data as data

URL='https://site.api.espn.com/apis/site/v2/sports/soccer/uefa.europa/scoreboard?dates=2026&limit=1000'
BACKUP=URL.replace('site.api.','site.web.api.')

def response(url,league='uefa.europa'):
    value=io.BytesIO(json.dumps(dict(events=[],leagues=[dict(slug=league)])).encode())
    value.geturl=lambda:url
    return value


class TransportTests(unittest.TestCase):
    def test_completed_cup_archive_preserves_provenance_and_rejects_tampering(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            raw='<title>Отчет о матче А - Б, 1 сентября 2026, Кубок России</title> А - Б - 1:0 ('.encode('cp1251')
            digest=hashlib.sha256(raw).hexdigest()
            source=dict(url='https://football.kulichki.net/ruscup/2026/matches/1.htm',sha256=digest,checked='2026-09-02T00:00:00+00:00')
            rows=data.cup_report_row(raw.decode('cp1251'),source);self.assertEqual(len(rows),1)
            data.immutable(root/'raw'/digest,raw)
            bundle=data.encoded(dict(rows=rows));key=hashlib.sha256(bundle).hexdigest()
            data.immutable(root/'snapshots'/(key+'.json'),bundle);(root/'latest').write_text(key)
            cache=data.cached_cup_history(root,datetime(2026,12,3,tzinfo=timezone.utc))
            self.assertEqual(cache[source['url']],rows)
            self.assertEqual(data.cached_cup_history(root,datetime(2026,9,3,tzinfo=timezone.utc)),{})
            (root/'raw'/digest).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'checksum'):data.cached_cup_history(root)

    def test_cup_requests_are_paced(self):
        request=data.urllib.request.Request('https://football.kulichki.net/ruscup/2026/')
        with patch.object(data,'CUP_LAST_REQUEST',10),patch.object(data.time,'monotonic',return_value=10.2),patch.object(data.time,'sleep') as sleep,patch.object(data.urllib.request,'urlopen'):
            data.open_source(request)
            self.assertAlmostEqual(sleep.call_args.args[0],.8)

    def test_denial_uses_same_competition_and_dates_on_official_backup(self):
        with TemporaryDirectory() as temp,patch.object(data.urllib.request,'urlopen',side_effect=[HTTPError(URL,403,'denied',{},None),response(BACKUP)]) as call:
            raw,source=data.fetch(URL,Path(temp))
            self.assertEqual(call.call_args_list[1].args[0].full_url,BACKUP)
            self.assertEqual(source['url'],URL)
            self.assertEqual(source['fetched_url'],BACKUP)
            self.assertEqual((Path(temp)/'raw'/source['sha256']).read_bytes(),raw)

    def test_primary_success_does_not_duplicate_request(self):
        with TemporaryDirectory() as temp,patch.object(data.urllib.request,'urlopen',return_value=response(URL)) as call:
            data.fetch(URL,Path(temp));self.assertEqual(call.call_count,1)

    def test_invalid_league_is_not_silently_retried_or_saved(self):
        with TemporaryDirectory() as temp,patch.object(data.urllib.request,'urlopen',return_value=response(URL,'eng.1')) as call:
            with self.assertRaisesRegex(ValueError,'mismatch'):data.fetch(URL,Path(temp))
            self.assertEqual(call.call_count,1);self.assertFalse((Path(temp)/'raw').exists())

    def test_both_fail_and_no_data_created(self):
        with TemporaryDirectory() as temp,patch.object(data.urllib.request,'urlopen',side_effect=HTTPError(URL,403,'denied',{},None)) as call:
            with self.assertRaises(HTTPError):data.fetch(URL,Path(temp))
            self.assertEqual(call.call_count,2);self.assertFalse((Path(temp)/'raw').exists())

    def test_no_arbitrary_host_or_redirect(self):
        with TemporaryDirectory() as temp,patch.object(data.urllib.request,'urlopen',return_value=response('https://example.org/')):
            with self.assertRaises(ValueError):data.fetch(URL,Path(temp))
            with self.assertRaises(ValueError):data.fetch(URL.replace('site.api.espn.com','example.org'),Path(temp))
