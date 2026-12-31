import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import health_monitor as h
from football_ucl_result_pipeline_v32 import due


class CalendarGuards(unittest.TestCase):
    def test_midnight(self):
        rows=[dict(id=f'fnk:{i}',home=str(i),away='B',competition='Чемпионат Англии') for i in range(4)]
        today=datetime(2026,1,2,tzinfo=h.MOSCOW)
        cards=[dict(r,status='finished',kickoff=today.timestamp()-7200) for r in rows]
        with patch.object(h,'db') as db:
            db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value=(json.dumps(cards),)
            resolved=h.reuse_finished_dates(rows+[dict(rows[0],away='C')])
        self.assertNotIn('kickoff',resolved[-1])
        from types import SimpleNamespace
        out=h.coverage(resolved[:4],set(),today.date(),lambda r:SimpleNamespace(**r))
        self.assertEqual((out['expected'],out['unverified']),(0,0))

    def test_ucl(self):
        now=datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'registry'
            with sqlite3.connect(db) as c:
                c.executescript('CREATE TABLE fixtures(id,competition,kickoff_utc); CREATE TABLE results(fixture_id);')
                with self.assertRaises(ValueError):due(db,now)
                c.execute("INSERT INTO fixtures VALUES(1,'UCL',?)",(now.isoformat(),))
                c.commit()
                self.assertFalse(due(db,now))
                self.assertTrue(due(db,now+timedelta(hours=12)))
                c.execute('INSERT INTO results VALUES(1)')
                c.commit()
                self.assertFalse(due(db,now+timedelta(days=2)))
            c.close()
