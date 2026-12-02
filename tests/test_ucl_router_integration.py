import unittest
import time

from types import SimpleNamespace
from unittest.mock import patch

import forecast_service as service
import football_forecast_router as router


class UCLRouterTests(unittest.TestCase):

    def setUp(self):

        self.match = SimpleNamespace(
            id="s365:2549416",
            competition="Лига чемпионов УЕФА",
            home="Барселона",
            away="Манчестер Сити",
            kickoff=time.time() + 86400,
            status="scheduled",
        )

    def test_ucl_family(self):

        self.assertEqual(
            router.family_for_competition(
                self.match.competition
            ),
            "UCL-Poisson12-or-Elo",
        )

    def test_ucl_supported(self):

        self.assertTrue(router.supported(self.match))

    def test_no_legacy_or_ollama_fallback(self):

        def forbidden(*args, **kwargs):

            raise AssertionError(
                "Legacy or Ollama was called"
            )

        context = SimpleNamespace(
            clock=time.time,
            page=forbidden,
        )

        with patch(
            "football_ucl_single_v31.calculate_match",
            side_effect=RuntimeError("Data unavailable"),
        ):

            with self.assertRaisesRegex(
                ValueError,
                "UCL unavailable",
            ):

                service.build(
                    context,
                    self.match,
                    forbidden,
                )

    def test_live_match_rejected(self):

        self.match.status = "live"

        with self.assertRaises(
            router.ForecastUnavailable
        ):

            router.calculate(self.match)

    def test_separate_journal_identity(self):

        record = dict(
            match_id=self.match.id,
            competition=self.match.competition,
            kind="champions_league",
            home=self.match.home,
            away=self.match.away,
            kickoff=self.match.kickoff,
            method="recent_form_poisson",
        )

        legacy_id = service.identity(record)

        record["method"] = "ucl_poisson_elo"

        self.assertNotEqual(
            legacy_id,
            service.identity(record),
        )

    def test_europa_league_separate_from_ucl(self):

        self.assertEqual(
            router.family_for_competition(
                "Лига Европы УЕФА"
            ),
            "UEL-Math-v1",
        )


if __name__ == "__main__":
    unittest.main()
