import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import football_europe_adapter_v1 as a
import football_soccer365_v8_mapping_v1 as mapping


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        override = patch.object(a, 'BASE', self.root)
        override.start()
        self.addCleanup(override.stop)

    def write(self, name, day, season='2026-27'):
        path = self.root / 'seriea_season' / name
        path.mkdir(parents=True)
        rows = [dict(home=str(i), away=str(j), id=i*20+j)
                for i in range(20) for j in range(20) if i != j]
        data = json.dumps(dict(matches=rows, competition='IT1', season=season,
                               schema=a.EXPECTED_SCHEMAS['SerieA'])).encode()
        (path/'calendar.json').write_bytes(data)
        (path/'manifest.json').write_text(json.dumps(dict(
            schema='bubus-seriea-season-archive-v1', content_id=name,
            fetched_utc=f'2025-01-{day:02d}T12:00:00Z',
            calendar_sha256=hashlib.sha256(data).hexdigest())))
        return path

    def test_select_latest_valid_by_time(self):
        old = self.write('z', 1)
        latest = self.write('a', 2)
        self.write('bad', 3, '2025-26')
        (self.write('broken', 4)/'calendar.json').write_text('{}')
        self.assertEqual(a.load_archive('SerieA')[0], latest)
        cutoff = datetime(2025, 1, 2, tzinfo=timezone.utc)
        self.assertEqual(a.load_archive('SerieA', cutoff=cutoff)[0], old)

    def test_ambiguous(self):
        self.write('a', 2)
        self.write('b', 2)
        with self.assertRaisesRegex(RuntimeError, 'ambiguous'):
            a.load_archive('SerieA')

    def test_scoped_mapping(self):
        teams = {line.split('|')[1].strip(): {} for line in
                 mapping.RAW_MAPPING['EPL'].strip().splitlines()}
        with patch.object(mapping.bridge_module, 'load_bridge', return_value={'EPL':teams}) as call:
            self.assertEqual(list(mapping.load_mapping(('EPL',))), ['EPL'])
            call.assert_called_once_with(('EPL',))
