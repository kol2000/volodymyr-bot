import time
import unittest

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch, Mock

import forecast_service as service
import football_forecast_router as router


class RPLRouterTests(unittest.TestCase):

    def setUp(self):

        self.match = SimpleNamespace(
            id="s365:999999",
            competition="Премьер-лига России",
            home="Зенит",
            away="Балтика",
            kickoff=time.time() + 86400,
            status="scheduled",
            url="https://soccer365.ru/",
            checked=time.time(),
        )

        self.engine = SimpleNamespace(
            clock=time.time
        )

    def test_rpl_family(self):

        self.assertTrue(router.supported(self.match))

        self.assertEqual(
            router.family_for_competition(
                self.match.competition
            ),
            "RPL-Ensemble50",
        )

    def test_no_legacy_fallback(self):

        model = Mock(
            side_effect=AssertionError(
                "Ollama must not be called"
            )
        )

        with patch(
            "football_rpl_single_v5.calculate_match",
            side_effect=RuntimeError(
                "Missing verified data"
            ),
        ) as calculate:

            with self.assertRaisesRegex(
                ValueError,
                "RPL unavailable",
            ):

                service.build(
                    self.engine,
                    self.match,
                    model,
                )

            calculate.assert_called_once()

        model.assert_not_called()

    def test_live_match_rejected(self):

        self.match.status = "live"

        with self.assertRaises(
            router.ForecastUnavailable
        ):

            router.calculate(
                self.match,
                now=datetime.now(timezone.utc),
            )

    def test_separate_journal_identity(self):

        record = dict(
            kind="rpl",
            home=self.match.home,
            away=self.match.away,
            kickoff=self.match.kickoff,
        )

        old = service.identity(dict(
            record,
            method="recent_form_poisson",
        ))

        new = service.identity(dict(
            record,
            method="rpl_ensemble50",
        ))

        self.assertNotEqual(old, new)

    def test_other_competitions_unchanged(self):

        for competition in router.LEAGUES:

            self.assertEqual(
                router.family_for_competition(
                    competition
                ),
                "V8",
            )

        self.assertEqual(
            router.family_for_competition(
                "Кубок России"
            ),
            "RussianCup-Math-v1",
        )


if __name__ == "__main__":
    unittest.main()
