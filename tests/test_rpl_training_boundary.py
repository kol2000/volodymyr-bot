import unittest
from copy import deepcopy
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

import football_rpl_single_v5 as single


class TrainingBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
        self.snapshot = dict(schema="bubus_rpl_adapter_v5", season=single.adapter.SEASON,
                             pending=[], results=[], upcoming=[], snapshot_id="original")

    def row(self, day):
        return dict(date=day, gw=17, home="Akron Togliatti", away="Orenburg")

    def test_today_missing_evidence_does_not_block(self):
        self.snapshot["results"] = [self.row("2026-12-05")]
        original = deepcopy(self.snapshot)
        scoped = single.training_snapshot(self.snapshot, self.now)
        self.assertEqual(single.validate_evidence(scoped, self.now), [])
        self.assertEqual(self.snapshot, original)
        self.assertEqual(scoped["snapshot_id"], "original")

    def test_yesterday_missing_evidence_still_blocks(self):
        self.snapshot["results"] = [self.row("2026-12-04"), self.row("2026-12-05")]
        with TemporaryDirectory() as tmp, patch.object(single.verify, "VERIFIED", Path(tmp)):
            scoped = single.training_snapshot(self.snapshot, self.now)
            self.assertEqual(len(scoped["results"]), 1)
            with self.assertRaisesRegex(single.RPLUnavailable, "Missing verification"):
                single.validate_evidence(scoped, self.now)

    def test_moscow_midnight_activates_evidence_requirement(self):
        self.snapshot["results"] = [self.row("2026-12-05")]
        midnight = datetime(2026, 12, 5, 21, tzinfo=timezone.utc)
        self.assertEqual(len(single.training_snapshot(self.snapshot, midnight)["results"]), 1)

    def test_future_result_rejected(self):
        self.snapshot["results"] = [self.row("2026-12-06")]
        with self.assertRaisesRegex(single.RPLUnavailable, "Future historical"):
            single.training_snapshot(self.snapshot, self.now)

    def test_invalid_date_rejected(self):
        self.snapshot["results"] = [self.row("invalid")]
        with self.assertRaises(ValueError):
            single.training_snapshot(self.snapshot, self.now)

    def test_pending_not_removed(self):
        self.snapshot["pending"] = [{"reason": "conflict"}]
        with self.assertRaisesRegex(single.RPLUnavailable, "Unresolved"):
            single.validate_evidence(single.training_snapshot(self.snapshot, self.now), self.now)
