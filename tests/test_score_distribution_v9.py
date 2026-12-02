import unittest

from football_score_distribution_v9 import (
    reweight,
    summarize,
    outcome_probabilities,
)


class DistributionTests(unittest.TestCase):

    def setUp(self):

        self.grid = {
            (0, 0): .10,
            (1, 0): .20,
            (0, 1): .15,
            (1, 1): .20,
            (2, 1): .20,
            (1, 2): .15,
        }

    def test_target_outcomes(self):

        target = (.60, .25, .15)

        adjusted = reweight(self.grid, target)

        result = outcome_probabilities(adjusted)

        for a, b in zip(result, target):
            self.assertAlmostEqual(a, b, places=12)

    def test_total_mass(self):

        adjusted = reweight(
            self.grid, (.5, .3, .2)
        )

        self.assertAlmostEqual(
            sum(adjusted.values()), 1
        )

    def test_identity(self):

        target = outcome_probabilities(self.grid)
        adjusted = reweight(self.grid, target)

        for score in self.grid:
            self.assertAlmostEqual(
                adjusted[score], self.grid[score]
            )

    def test_preserve_conditional_score_ratios(self):

        adjusted = reweight(
            self.grid, (.6, .25, .15)
        )

        self.assertAlmostEqual(
            adjusted[(1, 0)] / adjusted[(2, 1)],
            self.grid[(1, 0)] / self.grid[(2, 1)]
        )

    def test_no_mutation(self):

        original = dict(self.grid)

        reweight(self.grid, (.6, .25, .15))

        self.assertEqual(self.grid, original)

    def test_invalid_probability(self):

        with self.assertRaises(ValueError):
            reweight(self.grid, (.8, .3, .2))

    def test_nan_probability(self):

        with self.assertRaises(ValueError):
            reweight(self.grid, (float("nan"), .3, .2))

    def test_negative_grid(self):

        self.grid[(0, 0)] = -.1

        with self.assertRaises(ValueError):
            reweight(self.grid, (.6, .25, .15))

    def test_missing_outcome(self):

        with self.assertRaises(ValueError):
            reweight({(0, 0): 1.0}, (.6, .25, .15))

    def test_summary(self):

        adjusted = reweight(
            self.grid, (.6, .25, .15)
        )

        value = summarize(adjusted)

        self.assertGreaterEqual(
            value["expected_home"], 0
        )

        self.assertGreaterEqual(
            value["expected_away"], 0
        )

        self.assertTrue(
            0 <= value["btts"] <= 1
        )

        overs = list(value["over"].values())

        self.assertEqual(
            overs, sorted(overs, reverse=True)
        )


if __name__ == "__main__":
    unittest.main()
