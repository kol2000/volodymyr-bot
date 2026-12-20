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
    def test_discovery(self):
        from bubus_mqtt import discovery,values
        topics=dict(discovery(30))
        self.assertEqual(len({p['unique_id'] for p in topics.values()}),22)
        self.assertIsNone(values(dict(checked=1,expires=50),{},51))
        self.assertEqual(topics,dict(discovery(30)))

    def test_passive_and_recovery(self):
        from operations import aggregate
        checks={'Soccer365':dict(status='unknown',detail='',checked=1),
                'ФНК':dict(status='error',detail='',checked=1)}
        a=aggregate(checks,{}, {},1)
        self.assertEqual(a['critical'],1)
        self.assertEqual(a['components']['Soccer365']['status'],'INFO')
        b=aggregate(checks,{},a,2)
        self.assertEqual(a['events'],b['events'])
        checks['ФНК'].update(status='ok',checked=3)
        self.assertEqual(aggregate(checks,{},b,3)['critical'],0)

    def test_bins_and_rps(self):
        from v8_audit import metrics
        a=metrics([([.4,.3,.3],0),([0,1,0],1),([0,0,1],2)])
        self.assertEqual(a['hits'],3)
        self.assertEqual(a['bins'][1]['n'],1)
        self.assertEqual(a['bins'][-1]['n'],2)
        self.assertAlmostEqual(a['rps'],.075)

    def test_no_future_result(self):
        from v8_audit import baselines
        m=dict(created=4,kickoff=5,competition='A',home='А',away='Б')
        self.assertEqual(baselines(m,[(dict(m,kickoff=2),dict(checked=4))])[1],0)

    def test_sparse(self):
        from ai_audit import measure
        self.assertNotIn('p99',measure(range(90)))
        self.assertEqual(measure(range(100))['p99'],98)
