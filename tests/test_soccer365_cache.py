import tempfile,unittest,sqlite3,time
from pathlib import Path
from unittest.mock import patch,Mock
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import soccer365_football as s
import soccer365_cache as cache
import soccer365_cooldown as gate
from live_football import FootballError
from test_soccer365 import ONLINE,ROWS,DAY,NOW,match_html

class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        gatefile=patch.object(gate,'FILE',Path(tmp.name)/'pause.json')
        gatefile.start()
        self.addCleanup(gatefile.stop)
        self.url=s.BASE+'/online/&date=2026-11-03'

    def test_parallel_requests_and_passive_reads(self):
        def slow(url):
            time.sleep(.04)
            return ONLINE
        with patch.object(s,'_download',side_effect=slow) as fetch:
            self.assertIsNone(cache.cached(self.url))
            with ThreadPoolExecutor(5) as pool:
                self.assertEqual(list(pool.map(s.fetch,[self.url]*10)),[ONLINE]*10)
            fetch.assert_called_once()
            self.assertEqual(cache.cached(self.url),ONLINE)
            with sqlite3.connect(cache.path()) as db:
                db.execute("UPDATE pages SET expires=0")
            self.assertEqual(s.fetch(self.url),ONLINE)
            self.assertEqual(fetch.call_count,2)

    def test_pause_limits_concurrent_requests(self):
        def blocked(url):
            gate.remember({'Retry-After':'172800'})
            raise FootballError('blocked')
        def run(i):
            with self.assertRaises(FootballError):
                s.fetch(s.BASE+f'/games/{i}/')
        with patch.object(s,'_download',side_effect=blocked) as fetch:
            with ThreadPoolExecutor(5) as pool:list(pool.map(run,range(1,9)))
            fetch.assert_called_once()
            self.assertGreater(gate.pause()['until'],time.time()+170000)

    def test_final_live_and_bad_response(self):
        url=s.BASE+'/games/123/'
        self.assertEqual(s._lifetime(url,match_html(ROWS[0],status='Завершён'),NOW),21600)
        self.assertEqual(s._lifetime(url,match_html(ROWS[0],status='12 мин'),NOW),30)
        with patch.object(s,'_download',return_value='bad') as fetch:
            s.fetch(url);s.fetch(url)
            self.assertEqual(fetch.call_count,2)

    def test_healthy_live_sources_skip_requests(self):
        primary=SimpleNamespace(day=lambda d:([s.broadcast(match_html(ROWS[0]),ROWS[0])],NOW))
        board=s.SupplementedScoreboard(primary=primary,clock=lambda:NOW)
        with patch.object(s,'_download',side_effect=AssertionError()) as request:
            board.day(DAY,calendar_ok=True)
            request.assert_not_called()

    def test_query_fnk_first(self):
        primary=SimpleNamespace(prediction_matches=lambda *a:['fixture'])
        request=Mock(side_effect=AssertionError())
        board=s.SupplementedScoreboard(primary=primary,fetcher=request)
        self.assertEqual(board.prediction_matches(DAY,'team'),['fixture'])
        request.assert_not_called()

    def test_passive_live_then_failure(self):
        primary=SimpleNamespace(day=lambda d:([],NOW))
        request=Mock(return_value=ONLINE)
        board=s.SupplementedScoreboard(primary=primary,clock=lambda:NOW,fetcher=request)
        board.day(DAY,calendar_ok=True)
        request.assert_not_called()
        with patch.object(s,'listing',return_value=[]):
            board.day(DAY,calendar_ok=False)
        request.assert_called_once()

    def test_only_missing_fixture_triggers_fallback(self):
        from dataclasses import replace
        m=replace(s.broadcast(match_html(ROWS[0]),ROWS[0]),competition='Чемпионат Англии')
        primary=SimpleNamespace(day=lambda d:([m],NOW))
        request=Mock(return_value=ONLINE)
        board=s.SupplementedScoreboard(primary=primary,clock=lambda:NOW,fetcher=request)
        board.day(DAY,calendar_ok=True,gaps=[m])
        request.assert_not_called()
        board.day(DAY,calendar_ok=True,gaps=[replace(m,home='Другой клуб')])
        request.assert_called_once_with(s.BASE+'/online/')

    def test_disabled_blocks_cached_and_new_requests(self):
        from panel_settings import SettingsDB
        path=gate.FILE.with_name('bot.sqlite3')
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)')
        panel=SettingsDB(path)
        key='livefootball:soccer365:enabled'
        self.assertTrue(panel.read()['settings'][key])
        with patch.object(s,'_download',return_value=ONLINE) as download:
            s.fetch(self.url)
            panel.save({key:False},panel.read()['revision'])
            self.assertIsNone(cache.cached(self.url))
            for url in (self.url,s.BASE+'/games/123/'):
                with self.assertRaisesRegex(FootballError,'disabled'):s.fetch(url)
            download.assert_called_once()
            panel.save({key:True},panel.read()['revision'])
            self.assertTrue(gate.enabled())

    def test_passive_alerts(self):
        import health_monitor as h
        checks={k:h.result('ok','') for k in ('ФНК','Sports.ru','Полнота прогнозов','Свежесть трансляций','Результаты прогнозов')}
        checks['Soccer365']=h.result('warn','капча')
        previous={'Soccer365':dict(count=2)}
        self.assertFalse(h.incident_step(previous,checks,time.time())[1])
        checks['ФНК']=h.result('unknown','Распознано матчей — 0')
        self.assertFalse(h.incident_step(previous,checks,time.time())[1])
        checks['Полнота прогнозов']=h.result('warn','пропуск')
        self.assertFalse(h.incident_step(previous,checks,time.time())[1])
        checks['Sports.ru']=h.result('warn','сбой')
        previous['Полнота прогнозов']=dict(count=2)
        self.assertEqual(h.incident_step(previous,checks,time.time())[1],['⚠ Полнота прогнозов: пропуск'])

    def test_calendar_complete_or_missing(self):
        import forecast_cycle as cycle
        from dataclasses import replace
        m=replace(s.broadcast(match_html(ROWS[0]),ROWS[0]),id='fnk:1',
                  competition='Чемпионат Англии',kickoff=NOW+3600)
        with patch('kulichki_football.KulichkiScoreboard.prediction_matches',return_value=[m]), patch(
                'forecast_reserve.calendar',return_value=[m]) as cal,patch.object(s,'fetch',return_value=ONLINE) as request:
            self.assertEqual(len(cycle.calendar_rows(DAY)),1)
            request.assert_not_called()
            cal.return_value=[m,replace(m,home='Another club',kickoff=NOW-86400)]
            self.assertEqual(len(cycle.calendar_rows(DAY)),1)
            request.assert_not_called()
            cal.return_value=[m,replace(m,home='Another club')]
            with patch('forecast_cycle.time.time',return_value=NOW),patch(
                    'forecast_reserve.verified_upcoming',side_effect=FootballError('missing')):
                self.assertGreater(len(cycle.calendar_rows(DAY)),1)
            request.assert_called_once()
