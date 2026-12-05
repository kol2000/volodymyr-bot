import unittest

from datetime import datetime, timezone

from football_rpl_adapter_v5 import (
    reconcile,
    parse_secondary_date,
    TEAMS,
)


class AdapterTests(unittest.TestCase):

    def setUp(self):

        self.now = datetime(
            2026, 12, 2, tzinfo=timezone.utc
        )

        self.primary = []
        self.secondary = {1: []}
        self.reference = []

        teams = sorted(TEAMS)

        for i in range(0, 16, 2):

            home, away = teams[i:i+2]

            self.primary.append(dict(
                gw=1,
                home=home,
                away=away,
                kickoff_msk=datetime(
                    2026, 11, 28, 19, 30
                ),
                gh=2,
                ga=1,
            ))

            self.secondary[1].append(dict(
                home=home,
                away=away,
                date="28 ноября 19:30",
                score="2:1",
                status="Завершен",
                url="https://sport-express.net/football/n/russia/premier/match-test/",
            ))

            self.reference.append(dict(
                gw=1,
                date="2026-11-28",
                home=home,
                away=away,
                ft_home=2,
                ft_away=1,
            ))

    def run_adapter(self):

        return reconcile(
            self.primary,
            self.secondary,
            self.reference,
            self.now,
        )

    def test_complete_round(self):

        result = self.run_adapter()

        self.assertEqual(len(result["results"]), 8)
        self.assertFalse(result["production_eligible"])

    def test_missing_primary_today_waits_without_promoting_final(self):
        self.now = datetime(2026, 11, 28, 20, tzinfo=timezone.utc)
        self.primary[0].update(gh=None, ga=None)
        self.reference = self.reference[1:]
        result = self.run_adapter()
        self.assertEqual(len(result['results']), 7)
        self.assertEqual(result['pending'][0]['status'], 'awaiting_primary_result')
        self.assertNotIn('ft_home', result['pending'][0])

    def test_missing_primary_previous_day_still_blocks(self):
        self.primary[0].update(gh=None, ga=None)
        self.reference = self.reference[1:]
        with self.assertRaisesRegex(RuntimeError, 'Result conflict'):
            self.run_adapter()

    def test_score_conflict(self):

        self.secondary[1][0]["score"] = "0:0"

        with self.assertRaises(RuntimeError):
            self.run_adapter()

    def test_kickoff_conflict(self):

        self.secondary[1][0]["date"] = (
            "28 ноября 18:30"
        )

        with self.assertRaises(RuntimeError):
            self.run_adapter()

    def test_reference_conflict(self):

        self.reference[0]["ft_home"] = 5

        with self.assertRaises(RuntimeError):
            self.run_adapter()

    def test_incomplete_round(self):

        self.primary.pop()

        with self.assertRaises(RuntimeError):
            self.run_adapter()

    def test_duplicate_fixture(self):

        self.primary.append(self.primary[0])

        with self.assertRaises(RuntimeError):
            self.run_adapter()

    def test_missing_secondary(self):

        self.secondary[1].pop()

        with self.assertRaises(RuntimeError):
            self.run_adapter()

    def test_unknown_team(self):

        self.primary[0]["home"] = "Unknown FC"

        with self.assertRaises(RuntimeError):
            self.run_adapter()

    def test_future_finished_result(self):

        self.primary[0]["kickoff_msk"] = datetime(
            2026, 12, 5, 19, 30
        )

        self.secondary[1][0]["date"] = (
            "5 декабря 19:30"
        )

        with self.assertRaises(RuntimeError):
            self.run_adapter()

    def test_spring_year(self):

        value = parse_secondary_date(
            "15 марта 19:30"
        )

        self.assertEqual(value.year, 2027)

    def test_autumn_year(self):

        value = parse_secondary_date(
            "15 сентября 19:30"
        )

        self.assertEqual(value.year, 2026)

    def test_stable_snapshot(self):

        a = self.run_adapter()
        b = self.run_adapter()

        self.assertEqual(
            a["snapshot_id"], b["snapshot_id"]
        )


if __name__ == "__main__":
    unittest.main()
