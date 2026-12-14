import hashlib
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch, call

import football_rpl_update_v3 as update
import rpl_source_route as route


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        for key,path in [('BASE',root),('REFERENCE',root/'ref'),('SNAPSHOTS',root/'snapshots')]:
            p=patch.object(update,key,path)
            p.start()
            self.addCleanup(p.stop)
        update.REFERENCE.write_bytes(b'baseline')
        update.SNAPSHOTS.mkdir()
        self.digest=hashlib.sha256(b'csv').hexdigest()
        self.csv=update.SNAPSHOTS/(self.digest+'.csv')
        self.csv.write_bytes(b'csv')
        self.csv.with_suffix('.json').write_text(json.dumps(dict(
            results_sha256=self.digest,source_url=update.source.URL,
            reference_sha256=hashlib.sha256(b'baseline').hexdigest())))

    @patch.object(update.time,'sleep')
    def test_recover_and_coalesce_verify(self,sleep):
        failure=urllib.error.URLError(TimeoutError())
        with patch.object(update,'fetch_and_compare',side_effect=[failure]*3+[dict(sha256=self.digest)]) as fetch, patch.object(
                update,'save_snapshot') as save,patch.object(update.time,'time',return_value=1000):
            update.scheduled_update()
            update.scheduled_update()
            self.assertEqual(fetch.call_count,4)
            save.assert_called_once()
            self.assertEqual(sleep.call_args_list,[call(90),call(240),call(480)])
        self.assertTrue(update.recent_snapshot(1016))
        self.assertFalse(update.recent_snapshot(999))
        self.assertFalse(update.recent_snapshot(1360))
        update.REFERENCE.write_bytes(b'changed')
        self.assertFalse(update.recent_snapshot(1016))
        update.REFERENCE.write_bytes(b'baseline')
        self.csv.write_bytes(b'corrupted')
        self.assertFalse(update.recent_snapshot(1016))

    @patch.object(update.time,'sleep')
    def test_exhaustion_and_integrity_errors(self,sleep):
        for error,count in [(TimeoutError(),4),(RuntimeError('conflict'),1)]:
            with patch.object(update,'fetch_and_compare',side_effect=error) as fetch:
                with self.assertRaises(type(error)):update.scheduled_update()
                self.assertEqual(fetch.call_count,count)
                self.assertFalse((update.BASE/'last_success.json').exists())

    def test_unchanged_route_checks_ownership_without_network(self):
        state=update.BASE/'addresses.json'
        values=['188.225.23.151']
        state.write_text(json.dumps(values))
        with patch.object(route,'STATE',state),patch.object(route,'addresses',return_value=values),patch.object(
                route,'probe') as probe,patch.object(route,'run',return_value=json.dumps(
                    [dict(gateway=route.GATEWAY,dev=route.DEVICE)])) as run:
            route.refresh()
            probe.assert_not_called()
            run.assert_called_once()
            run.return_value='[]'
            route.refresh()
            probe.assert_called_once()

    def test_route_recovers_only_transport_errors(self):
        with patch.object(route.time,'sleep') as sleep,patch.object(route,'apply',side_effect=[
                TimeoutError(),ConnectionResetError(),None,RuntimeError('conflict')]):
            route.refresh()
            with self.assertRaises(RuntimeError):route.refresh()
            self.assertEqual(sleep.call_args_list,[call(60),call(150)])
