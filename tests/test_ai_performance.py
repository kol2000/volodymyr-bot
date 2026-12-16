import io
import json
import os
import unittest
from unittest.mock import patch

import ai_performance as perf
import test_bot
from chat_services import ChatServices
from common import APIError, http_json
from inference import generation_stats
from quality_report import quality_report


class PerformanceTests(unittest.TestCase):
    def test_diagnostic_labels(self):
        from check_dialogues import timing_text
        sample = dict(answer_checked=True, seconds=2, metrics={'ttft_seconds': .21})
        self.assertIn('до первого фрагмента: 0.21', timing_text(sample))
        self.assertIn('вычисление', timing_text(dict(sample, local_reply='arithmetic')))

    def test_stream_failure_discards_partial_answer_and_switches_once(self):
        t = test_bot.BotTests()
        with patch.dict(os.environ, BUBUS_AI_ROUTE_DIALOGUE='1', BUBUS_AI_PERF='1'):
            t.setUp()
        self.addCleanup(t.tearDown)
        t.bind()
        draft = io.BytesIO(b'{"message":{"content":"partial"}}\n')
        final = io.BytesIO(json.dumps(dict(done=True, message=dict(content='Да нормально а ти как'))).encode())
        with patch('urllib.request.urlopen', side_effect=[draft, final]) as network, \
                patch('bot.find_examples', return_value=[]):
            t.bot.process_job(t.manual_job(text='Бубус как дела?'))
        self.assertEqual(network.call_count, 2)
        self.assertEqual(len(t.telegram.sent), 1)
        self.assertNotIn('partial', t.telegram.sent[0][1])
        self.assertIn('нормально', t.telegram.sent[0][1])
        self.assertEqual(t.store.get('metrics:-100')['model_switch'], 1)

    def test_exact_only(self):
        for text, value in [('посчитай 12 × 3', '36'), ('Бубус, вычисли 15 * 3', '45'),
                            ('сколько будет -4 + 8?', '4'), ('вычисли 20 / 4', '5'),
                            ('посчитай 3-5', '-2'), ('посчитай 3÷0', 'нельзя.')]:
            self.assertTrue(perf.arithmetic(text).endswith(value), text)
        for text in ['1-0', 'вычисли 15*3 и объясни', 'счёт 2-1', 'сколько 1 / 3',
                     '100 евро', 'вычисли 9**9', 'посчитай 5 + 2 * 3', 'сколько 5.2 * 5']:
            self.assertIsNone(perf.arithmetic(text), text)

    def test_preserve_context(self):
        data = dict(context_scope='current_request', detail='brief',
                    current_request='Объясни почему появляется конденсат?')
        self.assertTrue(perf.standalone(data))
        for extra in [dict(current_participant={'facts':[1]}), dict(dialogue=[1]),
                      dict(current_participant={'conversation':[1]}), dict(response_control='example'),
                      dict(quoted_message='ответ'), dict(chat_memories=['мнение']),
                      dict(current_request='Почему WiFi медленнее кабеля?')]:
            self.assertFalse(perf.standalone(dict(data, **extra)))

    def request(self, data):
        with patch('urllib.request.urlopen', return_value=io.BytesIO(data)):
            return http_json('http://localhost/api/chat', {'stream':True}, timeout=3)

    def test_stream_keeps_metadata_and_first_nonempty_chunk(self):
        rows = [dict(message=dict(content=t)) for t in ('', 'При', 'вет')]
        rows.append(dict(done=True, eval_count=4, done_reason='stop'))
        data = b'\n'.join(json.dumps(r).encode() for r in rows)
        with patch('common.time.monotonic', side_effect=[0,0,.1,.11,.25,.3,.4,.45,.6]):
            result = self.request(data)
        self.assertEqual(result['message']['content'], 'Привет')
        self.assertEqual(result['eval_count'], 4)
        self.assertEqual(generation_stats(result, .6)['ttft_seconds'], .25)
        self.assertNotIn('ttft_seconds', generation_stats({}, .1))

    def test_no_partial_output(self):
        for bad in [b'', b'{"error":"private"}', b'[]', b'not-json', b'x'*262145]:
            with self.assertRaises(APIError):
                self.request(b'{"message":{"content":"draft"}}\n'+bad)
        with patch('common.time.monotonic', side_effect=[0,0,4]), self.assertRaises(APIError) as err:
            self.request(b'{"done":true}')
        self.assertEqual(err.exception.code, 408)

    def test_vm_metrics(self):
        self.assertEqual(perf.vm_usage(None, None), {})
        self.assertEqual(perf.vm_usage((100, 40, 100), (120, 55, 102)),
                         {'vm_ram_mib':102, 'vm_cpu_percent':25})

    def test_cache_keeps_recent_without_extending_ttl(self):
        service = ChatServices()
        with patch('chat_services.time.time', return_value=10):
            for i in range(100):
                service.cached(i, 60, lambda: i)
        with patch('chat_services.time.time', return_value=61):
            self.assertEqual(service.cached(0, 60, lambda: 5), 0)
            service.cached(100, 60, lambda: 100)
            self.assertIn(0, service.cache)
            self.assertNotIn(1, service.cache)
            self.assertEqual(len(service.cache), 100)
        with patch('chat_services.time.time', return_value=71):
            self.assertEqual(service.cached(0, 60, lambda: 5), 5)

    def test_end_to_end(self):
        t = test_bot.BotTests()
        with patch.dict(os.environ, BUBUS_AI_ROUTE_DIALOGUE='1', BUBUS_AI_PERF='1'):
            t.setUp()
        self.addCleanup(t.tearDown)
        t.bind()
        with patch('bot.http_json') as call:
            t.bot.process_job(t.manual_job(text='Бубус, вычисли 15 * 3'))
            call.assert_not_called()
        self.assertIn('45', t.telegram.sent[0][1])
        self.assertEqual(t.store.get('metrics:-100')['arithmetic'], 1)
        with patch('bot.http_json', return_value={'message':{'content':'Стекло охлаждает влажный воздух.'},
                                                 '_ttft':.42}) as call:
            t.bot.process_job(t.manual_job(text='Объясни почему появляется конденсат?',reply_to=8))
            self.assertTrue(call.call_args.args[1]['stream'])
            self.assertTrue(call.call_args.args[1]['messages'][0]['content'].startswith(perf.BRIEF))
        self.assertIn('0.42', quality_report(t.store,-100))
