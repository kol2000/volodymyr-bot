import json
import os
import sqlite3
import unittest
from unittest.mock import patch

import inference_telemetry as telemetry
import test_bot
from common import APIError
from dialogue_router import SHORT_PROMPT, complexity
from inference import runner_options
from model_router import SECONDARY_MODEL, SECONDARY_URL


OK = {'message': {'content': 'нормально а ти как'}}


class Routing(unittest.TestCase):
    def setUp(self):
        self.t = test_bot.BotTests()
        with patch.dict(os.environ, BUBUS_AI_ROUTE_DIALOGUE='1'):
            self.t.setUp()
        self.addCleanup(self.t.tearDown)
        self.bot = self.t.bot
        self.t.bind()
        self.job = self.t.manual_job(text='Бубус, как дела?')
        self.payload = dict(model='qwen3:test', options=runner_options(num_predict=256), stream=True,
                            messages=[dict(role='system', content='SECRET_DIALOGUE')])

    def invoke(self, job=None):
        return self.bot.call_model(self.job if job is None else job, self.payload, 90)

    def test_panel_policy(self):
        with patch('bot.http_json',return_value=OK) as call:
            self.invoke(dict(self.job,_dialogue_models='short_secondary'))
            self.assertEqual(call.call_args.args[0],SECONDARY_URL+'/api/chat')
        with patch('bot.http_json',side_effect=APIError('down',503)) as call:
            with self.assertRaises(APIError):
                self.invoke(dict(self.job,_dialogue_models='primary'))
            self.assertEqual(call.call_count,1)

    def test_exact_intent(self):
        for text in ['как дела?', 'Бубус пошути про кота', 'чем занимаешься?']:
            self.assertEqual(complexity({'text': text}), 'short')
        for text in ['как дела у команды', 'Бубус, как дела? А курс?', 'как дела в РПЛ?',
                     'Рассчитай 35 * 70', 'пошути про то что я сказал', 'расскажи шутку про кота и пса']:
            self.assertNotEqual(complexity({'text': text}), 'short')
        for field in ('dialogue_id', 'quoted_message', 'is_reply', '_revision', 'response_control',
                      'detailed', 'request_updates'):
            self.assertEqual(complexity(dict(self.job, **{field: 1})), 'context')

    def test_compact_then_full_quality_retry(self):
        with patch('bot.http_json', return_value=OK) as call:
            self.invoke()
            self.assertEqual(call.call_args.args[1]['messages'][0]['content'], SHORT_PROMPT)
            self.invoke()
            self.assertEqual(call.call_args.args[1], self.payload)
            with self.assertRaises(APIError):
                self.invoke()
            self.assertEqual(call.call_count, 2)

    def test_queue_pressure_and_context(self):
        self.bot.jobs.put({})
        with patch('bot.http_json', return_value=OK) as call:
            self.invoke()
            self.assertEqual(call.call_args.args[1]['model'], SECONDARY_MODEL)
            self.invoke(self.t.manual_job(text='Реши задачу'))
            self.assertEqual(call.call_args.args[1], self.payload)
            self.bot.active_analytics = True
            self.invoke(self.t.manual_job(text='как дела?'))
            self.assertEqual(call.call_args.args[1]['model'], self.payload['model'])

    def test_failover_circuit_and_recovery(self):
        for bad in [APIError('secret', 503), APIError('secret', 429), TimeoutError(),
                    {'error': 'busy'}, None, {'message': {'content': '  '}}]:
            with self.subTest(bad=bad):
                self.bot.dialogue_router.until.clear()
                job = self.t.manual_job(text='Объясни закон Ома')
                with patch('bot.http_json', side_effect=[bad, OK, OK, OK]) as call:
                    self.assertIs(self.invoke(job), OK)
                    self.assertEqual(job['_metrics']['model_switch'], 1)
                    self.assertEqual(job['_metrics']['model_errors'], 1)
                    self.assertEqual(job['_metrics']['model_calls'], 2)
                    reserve = call.call_args.args[1]
                    self.assertFalse(reserve['think'])
                    self.assertEqual(reserve['messages'], self.payload['messages'])
                    self.assertEqual(reserve['options']['num_thread'], 14)
                    self.invoke(self.t.manual_job(text='новый вопрос'))
                    self.assertTrue(call.call_args.args[0].startswith(SECONDARY_URL))
                    self.bot.dialogue_router.until['primary'] = 0
                    self.invoke(self.t.manual_job(text='новый вопрос'))
                    self.assertEqual(call.call_args.args[1], self.payload)

    def test_secondary_overload_reverses_route(self):
        self.bot.jobs.put({})
        with patch('bot.http_json', side_effect=[APIError('busy', 429), OK]) as call:
            self.assertIs(self.invoke(), OK)
            self.assertEqual(call.call_args_list[0].args[1]['model'], SECONDARY_MODEL)
            self.assertEqual(call.call_args.args[1]['model'], self.payload['model'])

    def test_logic_without_question_mark_uses_thoughtful_handler(self):
        job = self.t.manual_job(text='Бубус, вычисли 120 / 5 и объясни решение')
        with patch.object(self.bot, 'generate_thoughtful', return_value='Ответ 24') as handler:
            self.bot.process_snapshot(job)
            handler.assert_called_once()
            self.assertTrue(job['thoughtful'])

    def test_preserve_remaining_budget(self):
        clock = [100.]
        def fail_then_recover(url, payload, timeout):
            if clock[0] == 100:
                self.assertLess(timeout, 90)
                clock[0] += 57
                raise TimeoutError()
            self.assertLessEqual(timeout, 33)
            return OK
        with patch('dialogue_router.time.monotonic', side_effect=lambda: clock[0]), \
                patch('bot.http_json', side_effect=fail_then_recover):
            self.assertIs(self.invoke(self.t.manual_job(text='сложный вопрос')), OK)

    def test_no_context_loss_in_reply(self):
        with patch('bot.http_json', return_value=OK) as call:
            self.invoke(dict(self.job, is_reply=True))
            self.assertEqual(call.call_args.args[1], self.payload)

    def test_telegram_once_after_switch(self):
        with patch('bot.http_json', side_effect=[APIError('simulated', 503), OK]), \
                patch('bot.find_examples', return_value=[]):
            self.bot.process_job(self.job)
        self.assertEqual(len(self.t.telegram.sent), 1)
        self.assertEqual(self.t.store.get('metrics:-100')['model_switch'], 1)

    def test_no_retry_for_access_denied_or_expired(self):
        with patch('bot.http_json', side_effect=APIError('denied', 403)) as call:
            with self.assertRaises(APIError):
                self.invoke()
            self.job['_model_deadline'] = 0
            with self.assertRaises(APIError):
                self.invoke()
            self.assertEqual(call.call_count, 1)

    def test_both_down_no_retry_storm(self):
        with patch('bot.http_json', side_effect=APIError('offline')) as call:
            for _ in range(3):
                with self.assertRaises(APIError):
                    self.invoke(self.t.manual_job(text='расскажи'))
            self.assertEqual(call.call_count, 2)

    def test_no_secondary_for_specialized_jobs(self):
        with patch('bot.http_json', side_effect=APIError('offline')) as call:
            for extra in [dict(automatic=True), dict(utility={'kind': 'football_prediction'})]:
                with self.assertRaises(APIError):
                    self.invoke(dict(self.job, **extra))
            self.assertEqual(call.call_count, 2)

    def test_decision_is_private(self):
        with patch.object(telemetry, 'DB_PATH', self.t.database), patch.dict(os.environ, BUBUS_AI_TELEMETRY='1'):
            with patch('bot.http_json', side_effect=[APIError('SECRET_ERROR', 503), OK]):
                self.invoke(self.t.manual_job(text='объясни SECRET_INPUT'))
            with sqlite3.connect(self.t.database) as db:
                rows = db.execute('SELECT route,metrics FROM inference_events ORDER BY cursor_id').fetchall()
            self.assertNotIn('SECRET', repr(rows))
            self.assertEqual([(r, json.loads(m)['decision']) for r, m in rows],
                             [('primary', 'logic'), ('secondary', 'server')])
