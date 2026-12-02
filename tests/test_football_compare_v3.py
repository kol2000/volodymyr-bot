import unittest
from collections import defaultdict
from datetime import date
from football_backtest import Fixture
from football_compare_v3 import elo_probabilities, update_rating, expected_home

class EloTests(unittest.TestCase):
    def test_probabilities_normalized(self):
        p = elo_probabilities((.44,.29,.27), 1600, 1450)
        self.assertAlmostEqual(sum(p), 1)
        self.assertGreater(p[0], .44)
        self.assertAlmostEqual(p[1], .29)

    def test_winners_gain_rating(self):
        ratings = defaultdict(lambda: 1500.0)
        m = Fixture(date(2024, 10, 1), 'EPL', 'A', 'B', (2,0))
        update_rating(ratings, m)
        self.assertGreater(ratings['EPL','A'], 1500)
        self.assertLess(ratings['EPL','B'], 1500)
        self.assertAlmostEqual(ratings['EPL','A']+ratings['EPL','B'], 3000)

    def test_no_cross_league_contamination(self):
        ratings = defaultdict(lambda: 1500.0)
        update_rating(ratings, Fixture(date(2024,10,1), 'EPL', 'A','B', (2,0)))
        self.assertEqual(ratings['LaLiga', 'A'], 1500)

    def test_home_advantage(self):
        self.assertGreater(expected_home(1500,1500), .5)

if __name__ == '__main__':
    unittest.main()
