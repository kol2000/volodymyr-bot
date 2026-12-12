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

    def test_calendar_complete_or_missing(self):
        import forecast_cycle as cycle
        from dataclasses import replace
        m=replace(s.broadcast(match_html(ROWS[0]),ROWS[0]),id='fnk:1')
        with patch('kulichki_football.KulichkiScoreboard.prediction_matches',return_value=[m]), patch(
                'forecast_reserve.calendar',return_value=[m]) as cal,patch.object(s,'fetch',return_value=ONLINE) as request:
            self.assertEqual(len(cycle.calendar_rows(DAY)),1)
            request.assert_not_called()
            cal.return_value=[m,replace(m,home='Another club')]
            self.assertGreater(len(cycle.calendar_rows(DAY)),1)
            request.assert_called_once()
