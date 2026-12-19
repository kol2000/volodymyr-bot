import unittest
from test_turn_context import TurnTests as _Turn


class Comparison(_Turn):
    def test_smart_pair(self):
        for enabled in (False,True):
            for explicit in (False,True):
                case=_Turn()
                case.setUp()
                self.addCleanup(case.doCleanups)
                case.store.set('smart_replies',enabled)
                text=('Бубус, ' if explicit else '')+'Да кто ж этого не знает?'
                case.bot.handle(case.f.update(text,104,reply=case.session()))
                self.assertEqual(case.bot.jobs.empty(),enabled and not explicit)


def load_tests(loader,tests,pattern):
    return unittest.TestSuite([Comparison('test_smart_pair'),loader.loadTestsFromTestCase(Stats)])


class Stats(unittest.TestCase):
    def test_sparse(self):
        from ai_audit import measure
        self.assertNotIn('p99',measure(range(90)))
        self.assertEqual(measure(range(100))['p99'],98)
