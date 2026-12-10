import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import football_europe_adapter_v3 as v3
import football_europe_adapter_v4 as v4


class LaLigaQuarantineTests(unittest.TestCase):

    def test_conflicting_date(self):
        fixtures = [
            {
                "match_id": "102326",
                "home": "Team A",
                "away": "Team B",
                "date": "2026-12-09",
            },
            {
                "match_id": "102327",
                "home": "Team B",
                "away": "Team A",
                "date": "2026-10-10",
            },
        ]

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "LaLiga_2026-27.csv"

            path.write_text(
                "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR\n"
                "SP1,10/10/2026,Team A,Team B,0,5,A\n"
                "SP1,10/10/2026,Team B,Team A,2,1,H\n"
            )

            with patch.dict(v3.mapping.ALIASES, {"LaLiga": {}}):
                results = v3.load_csv_results(
                    "LaLiga", fixtures, source_dir=tmp
                )

            bad = results["102326"]

            self.assertEqual(
                bad["quarantine_reason"],
                "result_calendar_date_mismatch",
            )

            self.assertNotIn("home_score", bad)
            self.assertNotIn("away_score", bad)

            good = results["102327"]

            self.assertEqual(good["home_score"], 2)
            self.assertEqual(good["away_score"], 1)

    def test_provider_cannot_bypass_quarantine(self):
        fixtures = [
            {
                "competition": "LaLiga",
                "match_id": str(i),
                "state_status": "STATE_UNAVAILABLE",
                "home_score": None,
                "away_score": None,
            }
            for i in range(380)
        ]

        fixtures[0].update({
            "state_status": "QUARANTINED",
            "quarantine_reason":
                "result_calendar_date_mismatch",
        })

        with patch.object(
            v4.v3, "load_all",
            return_value=(fixtures, {})
        ), patch.object(
            v4.audit, "load_provider",
            return_value=(
                {"0": (0, 5), "1": (2, 1)},
                {str(i): {} for i in range(380)},
                "test-sha",
            )
        ):
            matches, counts = v4.load_all(
                leagues=("LaLiga",)
            )

        self.assertEqual(len(matches), 380)
        self.assertEqual(
            matches[0]["state_status"], "QUARANTINED"
        )
        self.assertIsNone(matches[0]["home_score"])
        self.assertIsNone(matches[0]["away_score"])

        self.assertEqual(
            matches[1]["state_status"],
            "RESULT_PROVIDER_ONLY",
        )
        self.assertEqual(matches[1]["home_score"], 2)


if __name__ == "__main__":
    unittest.main()
