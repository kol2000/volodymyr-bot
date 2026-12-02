import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import forecast_report_selection as selection
import forecast_service as service


class SelectionTests(unittest.TestCase):

    def record(self, method, kickoff=2000000000):

        return dict(
            match_id="s365:123",
            competition="Чемпионат Англии",
            kind="european_league",
            home="Liverpool",
            away="Arsenal",
            kickoff=kickoff,
            method=method,
        )

    def run_selection(self, rows):

        with tempfile.TemporaryDirectory() as tmp:

            folder = Path(tmp)
            obs = folder / "observations"
            obs.mkdir()

            records = {}

            for r in rows:

                path = obs / (
                    service.identity(r) + ".json"
                )

                path.touch()
                records[path] = r

            with patch.object(
                selection,
                "read_observation",
                side_effect=lambda p: records[p],
            ):

                return selection.select(folder)

    def test_legacy_preserved(self):

        rows = [self.record("recent_form_poisson")]

        self.assertEqual(
            self.run_selection(rows), rows
        )

    def test_v8_preferred(self):

        legacy = self.record("recent_form_poisson")
        modern = self.record("v8_ensemble")

        self.assertEqual(
            self.run_selection([legacy, modern]),
            [modern],
        )

    def test_different_matches_preserved(self):

        rows = [
            self.record("recent_form_poisson"),
            self.record("v8_ensemble", 2000086400),
        ]

        self.assertEqual(
            len(self.run_selection(rows)), 2
        )

    def test_conflicting_specialized_models(self):

        rows = [
            self.record("v8_ensemble"),
            self.record("rpl_ensemble50"),
        ]

        with self.assertRaisesRegex(
            ValueError,
            "Conflicting specialized models",
        ):

            self.run_selection(rows)

    def test_ucl_preferred(self):

        legacy = dict(
            self.record("model_estimate"),
            competition="Лига чемпионов УЕФА",
            kind="champions_league",
        )

        modern = dict(
            legacy,
            method="ucl_poisson_elo",
        )

        self.assertEqual(
            self.run_selection([legacy, modern]),
            [modern],
        )

    def test_empty_journal(self):

        self.assertEqual(
            self.run_selection([]), []
        )


if __name__ == "__main__":
    unittest.main()
