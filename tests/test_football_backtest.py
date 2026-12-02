"""Standalone tests for football_backtest; no network, production bot or DB."""
import json
import tempfile
import unittest
from pathlib import Path
from datetime import date, timedelta
from football_backtest import Fixture, evaluate, loss, read_fixtures, stats




class BacktestTests(unittest.TestCase):
    @staticmethod
    def canonical(value):
        return value.casefold()

    def setUp(self):
        self.fixtures = []
        start = date(2025, 8, 1)
        for i in range(12):
            day = start + timedelta(days=i*7)
            self.fixtures.append(Fixture(day, 'EPL', 'Home', 'Away', (1, 0)))
            # Another match on the same day must not leak into the first.
            self.fixtures.append(Fixture(day, 'EPL', 'Other', 'Third', (0, 0)))

    def test_history_only_before_match_and_limit_eight(self):
        first_eval = date(2025, 9, 5)
        end = date(2026, 1, 1)
        # Validate chronological cutoff and bounded sample in the predictor itself.
        def predictor(home, away, h, a):
            self.assertLessEqual(len(h), 8)
            self.assertLessEqual(len(a), 8)
            self.assertGreaterEqual(min(len(h), len(a)), 5)
            return {'probabilities': [55, 25, 20]}
        out, skipped = evaluate(self.fixtures, first_eval, end,
                                predictor=predictor, canonical=self.canonical)
        self.assertEqual(len(out), 14)
        self.assertEqual(sum(skipped.values()), 0)
        self.assertEqual(out[0]['date'], '2025-09-05')

    def test_dates_and_league_are_isolated(self):
        fixtures = [Fixture(date(2025, 9, 1), 'EPL', 'Home', 'Away', (1, 0))] * 5
        fixtures += [Fixture(date(2025, 9, 15), 'LaLiga', 'Home', 'Away', (2, 0))]
        called = []
        def p(*args):
            called.append(args)
            return {'probabilities': [60, 20, 20]}
        rows, skipped = evaluate(fixtures, date(2025, 9, 15), date(2025, 10, 1), p, self.canonical)
        self.assertEqual(len(rows), 0)
        self.assertEqual(sum(skipped.values()), 1)
        self.assertEqual(called, [])

    def test_avoids_same_day_leakage(self):
        ds = date(2025, 8, 1)
        fixtures = [Fixture(ds + timedelta(days=7*i), 'EPL', 'A', 'B', (1, 0)) for i in range(5)]
        fixtures += [Fixture(ds + timedelta(days=35), 'EPL', 'A', 'B', (0, 1)),
                     Fixture(ds + timedelta(days=35), 'EPL', 'A', 'C', (7, 0))]
        lengths = []
        def pred(home, away, h, a):
            lengths.append((len(h), len(a), h[0]['score']))
            return {'probabilities':[50,25,25]}
        out, skipped = evaluate(fixtures, ds + timedelta(days=35), ds + timedelta(days=36), pred, self.canonical)
        self.assertEqual(len(out), 1)  # 'C' lacks history
        self.assertEqual(lengths, [(5, 5, (1, 0))])
        self.assertEqual(sum(skipped.values()), 1)

    def test_180_day_cutoff(self):
        ds = date(2024, 12, 1)
        old = [Fixture(ds + timedelta(days=33*i), 'EPL', 'A', 'B', (1, 1)) for i in range(5)]
        target = Fixture(date(2025, 7, 10), 'EPL', 'A', 'B', (1, 0))
        called = []
        def p(*args):
            called.append(args)
            return {'probabilities':[50, 25, 25]}
        rows, skipped = evaluate(old + [target], date(2025, 7, 1), date(2025, 8, 1),
                                 p, self.canonical)
        self.assertEqual(rows, [])
        self.assertEqual(sum(skipped.values()), 1)
        self.assertEqual(called, [])

    def test_json_reader_mixed_score_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'EPL_2025-26.json'
            path.write_text(json.dumps({'name':'sample','matches':[
                {'date':'2025-10-01','team1':'A','team2':'B','score':{'ft':[2,1]}},
                {'date':'2025-10-02','team1':'A','team2':'C','score':[0,0]},
                {'date':'2025-10-03','team1':'A','team2':'C','score':None},
            ]}), encoding='utf-8')
            rows, skipped = read_fixtures(Path(tmp), ['EPL'], ['2025-26'])
            self.assertEqual(len(rows),2)
            self.assertEqual(sum(skipped.values()),1)

    def test_loss_and_stats(self):
        ll, brier = loss((0.5, 0.3, 0.2), 'H')
        self.assertAlmostEqual(ll, -__import__('math').log(0.5))
        self.assertAlmostEqual(brier, (0.5-1)**2 + 0.3**2 + 0.2**2)


if __name__ == '__main__':
    unittest.main()
