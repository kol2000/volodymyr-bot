import copy
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from common import HTMLMessage
from live_football import MOSCOW
import football_daily as daily


class Store:
    def __init__(self): self.values = {'chat_id': -1001}
    def get(self, k, default=None): return copy.deepcopy(self.values.get(k, default))
    def set(self, k, v): self.values[k] = copy.deepcopy(v)


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 4, 12, tzinfo=MOSCOW).timestamp()
        self.bot = SimpleNamespace(store=Store(), allowed=lambda c: c == -1001,
            football=SimpleNamespace(enabled=lambda: True), telegram=Mock())
        self.bot.telegram.send.return_value = {'message_id': 123}
        self.state = dict(status='pending', pages=[daily.pack(HTMLMessage('calendar')), daily.pack(HTMLMessage('forecasts'))])
        self.key = 'football:daily:-1001:2026-12-04'

    def run_tick(self, now=None):
        with patch.object(daily, 'prepare', return_value=copy.deepcopy(self.state)), patch.object(daily.time, 'sleep'):
            daily.tick(self.bot, self.now if now is None else now)

    def test_noon_order_once_after_restart(self):
        self.run_tick(self.now - 1)
        self.bot.telegram.send.assert_not_called()
        self.run_tick()
        self.assertEqual([c.args[1] for c in self.bot.telegram.send.call_args_list], ['calendar', 'forecasts'])
        self.run_tick(self.now + 3600)
        self.assertEqual(self.bot.telegram.send.call_count, 2)

    def test_uncertain_never_retried(self):
        self.bot.telegram.send.side_effect = TimeoutError()
        self.run_tick(); self.run_tick()
        self.assertEqual(self.bot.telegram.send.call_count, 1)
        self.assertEqual(self.bot.store.get(self.key)['status'], 'uncertain')

    def test_crash_inflight_not_replayed(self):
        self.state['pages'][0]['status'] = 'sending'
        self.bot.store.set(self.key, self.state)
        self.run_tick()
        self.bot.telegram.send.assert_not_called()

    def test_resume_only_unsent_page(self):
        self.state['pages'][0]['status'] = 'sent'
        self.bot.store.set(self.key, self.state)
        self.run_tick()
        self.bot.telegram.send.assert_called_once_with(-1001, 'forecasts')

    def test_prepare_failure_safe_retry(self):
        with patch.object(daily, 'prepare', side_effect=ValueError('bad journal')) as p:
            daily.tick(self.bot, self.now)
            daily.tick(self.bot, self.now + 10)
            self.assertEqual(p.call_count, 1)
        self.bot.telegram.send.assert_not_called()

    def test_buttons_retained(self):
        self.state['pages'][0].update(reply_markup={'inline_keyboard': []}, prediction_buttons={'fp:0': {'kind': 'football_prediction'}})
        with patch('prediction_buttons.remember') as remember:
            self.run_tick()
            remember.assert_called_once()
            self.assertEqual(remember.call_args.args[3].prediction_buttons, self.state['pages'][0]['prediction_buttons'])

    def test_prepare_all_schedule_pages_before_forecasts(self):
        schedule = HTMLMessage('schedule 1')
        schedule.continuations = [HTMLMessage('schedule 2')]
        self.bot.football.answer = Mock(return_value=schedule)
        with patch.object(daily, 'select', return_value=[]):
            state = daily.prepare(self.bot, -1001, datetime.fromtimestamp(self.now, MOSCOW).date())
        self.assertEqual([p['text'] for p in state['pages'][:2]], ['schedule 1', 'schedule 2'])
        self.assertIn('Прогнозы на день', state['pages'][2]['text'])

    def test_new_day_does_not_replay_yesterday(self):
        self.bot.store.set(self.key, self.state)
        with patch.object(daily, 'prepare', return_value=copy.deepcopy(self.state)) as prepare, patch.object(daily.time, 'sleep'):
            daily.tick(self.bot, self.now + 86400)
            self.assertEqual(prepare.call_args.args[2].isoformat(), '2026-12-05')
        self.assertEqual(self.bot.store.get(self.key)['status'], 'pending')

    def test_render_date_escape_split(self):
        day = datetime.fromtimestamp(self.now, MOSCOW).date()
        row = dict(kickoff=self.now, home='<Команда>', away='Гость', score=[1, 2], probabilities=[.2, .3, .5],
                   competition='Чемпионат Франции', method='v8_ensemble', model_version='V8')
        pages = daily.forecast_pages(day, [row] * 60 + [dict(row, kickoff=self.now + 86400)])
        self.assertGreater(len(pages), 1)
        self.assertEqual(sum(str(p).count('⚽') for p in pages), 60)
        self.assertIn('&lt;Команда&gt;', pages[0])
        self.assertIn('время не подтверждено', pages[0])
        self.assertNotIn('победа Гость', pages[0])
        self.assertNotIn('V8', pages[0])
        self.assertIn('<b>1:2</b>', pages[0])
        self.assertTrue(all(len(p.encode('utf-16-le')) // 2 < 4096 for p in pages))

    def test_recommendation_removed(self):
        import forecast_service
        with patch.object(forecast_service, '_render', return_value='forecast'), patch('bet_recommendations.append') as append:
            self.assertEqual(forecast_service.render({}), 'forecast')
            append.assert_not_called()

    def test_calendar_fallback_keeps_verified_identity(self):
        import forecast_cycle as cycle
        from live_football import Match, FootballError
        m = Match('fnk:2026:123', 'Чемпионат Германии', 'Бавария', 'Падерборн', self.now,
                  'scheduled', '', None, None, 'https://football.kulichki.net/trans/2026/123-Bayern.htm')
        with patch.object(cycle.soccer, 'fetch', side_effect=FootballError('captcha')), \
             patch('forecast_reserve.calendar',return_value=[]), patch('soccer365_cache.cached',return_value=None), \
             patch('kulichki_football.KulichkiScoreboard.prediction_matches', return_value=[m]):
            rows = cycle.calendar_rows(datetime.fromtimestamp(self.now, MOSCOW).date())
        self.assertEqual(rows[0]['id'], m.id)
        self.assertIs(rows[0]['verified_match'], m)

    def test_empty_reserve_not_success(self):
        import forecast_cycle as cycle
        from live_football import FootballError
        with patch.object(cycle.soccer, 'fetch', side_effect=FootballError('captcha')), \
             patch('forecast_reserve.calendar',return_value=[]), \
             patch('soccer365_cache.cached',return_value=None), \
             patch('kulichki_football.KulichkiScoreboard.prediction_matches', return_value=[]):
            with self.assertRaisesRegex(FootballError, 'reserve_calendar_empty'):
                cycle.calendar_rows(datetime.fromtimestamp(self.now, MOSCOW).date())


if __name__ == '__main__': unittest.main()
