import unittest
from datetime import date, timedelta

import football_mega_backtest_v12 as m
import football_ucl_score_v30 as v30
import football_score_distribution_v9 as v9


class UCLScoreTests(unittest.TestCase):

    def setUp(self):

        self.day = date(2026, 12, 8)

        self.match = m.Match(
            self.day, "UCL", "A", "B",
            0, 0, "test",
        )

        self.history = [
            m.Match(
                self.day - timedelta(days=100-i),
                "UCL", "A", "B",
                i % 4, i % 3, "test",
            )
            for i in range(60)
        ]

    def test_grid_normalized(self):

        grid = v30.poisson_grid(1.7, 1.1)

        self.assertAlmostEqual(sum(grid.values()), 1)
        self.assertEqual(len(grid), 144)

    def test_poisson_parity(self):

        result = v30.calculate(
            self.history, self.match
        )

        expected = m.poisson1(
            self.history, self.match
        )

        self.assertEqual(result["used"], "Poisson12")

        for a,b in zip(
            result["probabilities"], expected
        ):
            self.assertAlmostEqual(a,b,places=10)

    def test_future_results_ignored(self):

        original = v30.calculate(
            self.history, self.match
        )

        future = m.Match(
            self.day + timedelta(days=1),
            "UCL", "A", "B",
            20, 0, "future",
        )

        modified = v30.calculate(
            self.history + [future],
            self.match,
        )

        self.assertEqual(original, modified)

    def test_same_day_results_ignored(self):

        original = v30.calculate(
            self.history, self.match
        )

        same_day = m.Match(
            self.day, "UCL", "A", "B",
            15, 0, "same-day",
        )

        modified = v30.calculate(
            self.history + [same_day],
            self.match,
        )

        self.assertEqual(original, modified)

    def test_elo_fallback(self):

        match = m.Match(
            self.day, "UCL", "A", "C",
            0, 0, "test",
        )

        result = v30.calculate(
            self.history, match
        )

        self.assertEqual(result["used"], "Elo")

        self.assertAlmostEqual(
            sum(result["probabilities"]), 1
        )

    def test_elo_probabilities_preserved(self):

        match = m.Match(
            self.day, "UCL", "A", "C",
            0, 0, "test",
        )

        ratings = v30.v15.ratings_before(
            self.history, self.day
        )

        expected = m.elo_probs(
            ratings["A"], ratings["C"]
        )

        result = v30.calculate(
            self.history, match
        )

        for a,b in zip(
            result["probabilities"], expected
        ):
            self.assertAlmostEqual(a,b,places=10)

    def test_insufficient_history(self):

        with self.assertRaises(ValueError):

            v30.calculate([], self.match)

    def test_invalid_rates(self):

        for value in (0, -1, float("nan"), 10):

            with self.assertRaises(ValueError):

                v30.poisson_grid(value, 1)

    def test_totals_monotonic(self):

        result = v30.calculate(
            self.history, self.match
        )

        values = [
            p for _,p in sorted(
                result["over"].items()
            )
        ]

        self.assertEqual(
            values, sorted(values, reverse=True)
        )

    def test_other_competition_rejected(self):

        match = m.Match(
            self.day, "RPL", "A", "B",
            0, 0, "test",
        )

        with self.assertRaises(ValueError):

            v30.calculate(self.history, match)

    def test_other_competition_history_ignored(self):

        original = v30.calculate(
            self.history, self.match
        )

        foreign = m.Match(
            self.day - timedelta(days=1),
            "RPL", "A", "B",
            20, 0, "test",
        )

        self.assertEqual(
            original,
            v30.calculate(
                self.history + [foreign],
                self.match,
            ),
        )

    def test_research_flag(self):

        result = v30.calculate(
            self.history, self.match
        )

        self.assertIs(
            result["production_eligible"], False
        )


if __name__ == "__main__":
    unittest.main()
