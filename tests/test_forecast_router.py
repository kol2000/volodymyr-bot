import unittest

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import football_forecast_router as router


class ForecastRouterTests(unittest.TestCase):

    def setUp(self):
        self.now = datetime(
            2026, 12, 1, 12,
            tzinfo=timezone.utc
        )

        self.match = SimpleNamespace(
            id="s365:123",
            competition="Чемпионат Германии",
            home="Бавария Мюнхен",
            away="Падерборн 07",
            kickoff=self.now.timestamp() + 7200,
            status="scheduled",
        )

        self.record = {
            "model": "V8",
            "league": "Bundesliga",
            "match_id": self.match.id,
            "competition": self.match.competition,
            "home": self.match.home,
            "away": self.match.away,
            "kickoff": self.match.kickoff,
            "production_eligible": False,
            "probabilities": {
                "home": 0.7,
                "draw": 0.2,
                "away": 0.1,
            },
        }

    def test_v8_success(self):
        with patch.object(
            router, "calculate_match",
            return_value=self.record
        ) as calculate:

            result = router.calculate(
                self.match, self.now
            )

            self.assertEqual(result, self.record)
            calculate.assert_called_once()

    def test_v8_failure_no_fallback(self):
        with patch.object(
            router, "calculate_match",
            side_effect=router.V8Unavailable("offline")
        ):
            with self.assertRaises(router.ForecastUnavailable):
                router.calculate(self.match, self.now)

    def test_legacy_rejected(self):
        record = dict(self.record, model="Legacy")

        with patch.object(
            router, "calculate_match",
            return_value=record
        ):
            with self.assertRaises(router.ForecastUnavailable):
                router.calculate(self.match, self.now)

    def test_wrong_team_rejected(self):
        record = dict(self.record, home="Другой клуб")

        with patch.object(
            router, "calculate_match",
            return_value=record
        ):
            with self.assertRaises(router.ForecastUnavailable):
                router.calculate(self.match, self.now)

    def test_invalid_probability_rejected(self):
        record = dict(self.record, probabilities={
            "home": float("nan"),
            "draw": 0.2,
            "away": 0.1,
        })

        with patch.object(
            router, "calculate_match",
            return_value=record
        ):
            with self.assertRaises(router.ForecastUnavailable):
                router.calculate(self.match, self.now)

    def test_unsupported_competition(self):
        self.match.competition = "Чемпионат Марса"

        with patch.object(router, "calculate_match") as calc:
            with self.assertRaises(router.ForecastUnavailable):
                router.calculate(self.match, self.now)

            calc.assert_not_called()

    def test_live_match_rejected(self):
        self.match.status = "live"

        with patch.object(router, "calculate_match") as calc:
            with self.assertRaises(router.ForecastUnavailable):
                router.calculate(self.match, self.now)

            calc.assert_not_called()

    def test_past_kickoff_rejected(self):
        self.match.kickoff = self.now.timestamp() - 1

        with patch.object(router, "calculate_match") as calc:
            with self.assertRaises(router.ForecastUnavailable):
                router.calculate(self.match, self.now)

            calc.assert_not_called()

    def test_wrong_league_rejected(self):
        record = dict(self.record, league="EPL")

        with patch.object(
            router, "calculate_match",
            return_value=record
        ):
            with self.assertRaises(router.ForecastUnavailable):
                router.calculate(self.match, self.now)


if __name__ == "__main__":
    unittest.main()
