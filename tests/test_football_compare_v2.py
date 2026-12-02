import unittest
from datetime import date, timedelta
from football_backtest import Fixture
from football_compare_v2 import candidate_prediction

class CandidateTests(unittest.TestCase):
    def test_no_history_refuses(self):
        self.assertIsNone(candidate_prediction('A','B',[], 'EPL', date(2026, 1, 1)))
    def test_future_and_same_day_never_used(self):
        today=date(2026,1,1)
        history=[]
        for k in range(130):
            d=today-timedelta(days=k+1)
            history.append(Fixture(d,'EPL',('A' if k%2==0 else 'C'),('D' if k%2==0 else 'B'),(2,1)))
        p=candidate_prediction('A','B',history,'EPL',today)
        noisy=history+[Fixture(today,'EPL','A','B',(15,0)),Fixture(today+timedelta(days=1),'EPL','A','B',(15,0))]
        self.assertEqual(p,candidate_prediction('A','B',noisy,'EPL',today))
        self.assertIsNotNone(p)
        self.assertAlmostEqual(sum(p),1)
    def test_ignores_other_league(self):
        today=date(2026,1,1)
        history=[Fixture(today-timedelta(days=k+1),'EPL','A' if k%2==0 else 'C','D' if k%2==0 else 'B',(1,1)) for k in range(130)]
        p=candidate_prediction('A','B',history,'EPL',today)
        self.assertEqual(p,candidate_prediction('A','B',history+[Fixture(today-timedelta(days=1),'SerieA','A','B',(15,0))],'EPL',today))

if __name__=='__main__': unittest.main()
