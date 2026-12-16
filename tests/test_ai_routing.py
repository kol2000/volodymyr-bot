import unittest
from unittest.mock import patch

import test_bot
from conversation import simple_greeting
from quality_report import quality_report
from situational_activity import activity_context


class RoutingTests(unittest.TestCase):
    def test_visual_backlog_does_not_take_service_slots(self):
        t = test_bot.BotTests()
        t.setUp()
        self.addCleanup(t.tearDown)
        t.bot.parallel_queues = True
        visual = t.bot.select_job_queue({'kind': 'visual'})
        for _ in range(visual.maxsize):
            visual.put_nowait({})
        self.assertTrue(visual.full())
        for kind in ('weather', 'currency', 'football', 'football_prediction'):
            self.assertTrue(t.bot.select_job_queue({'kind': kind}).empty())
        self.assertTrue(t.bot.jobs.empty())

    def test_salutations_and_mixed_intents(self):
        for word in ('привет', 'здарова', 'добрый день', 'здравствуйте', 'доброе утро', 'добрый вечер'):
            for prefix in ('', 'Бубус, ', 'бубс ', 'Володька! '):
                with self.subTest(word=word, prefix=prefix):
                    self.assertTrue(simple_greeting(prefix + word.upper() + '! 👋'))
            for extra in ('?', ' как дела', ' прогноз на ЦСКА', ' 500 евро', ' погода', ' https://example.org', ' @other', ' расскажи шутку'):
                with self.subTest(word=word, extra=extra):
                    self.assertFalse(simple_greeting('бубус ' + word + extra))

    def test_local_and_guarded(self):
        t = test_bot.BotTests()
        t.setUp()
        self.addCleanup(t.tearDown)
        t.bind()
        t.bot.pending_requests.clear()
        with patch.object(t.bot, 'call_model', side_effect=AssertionError) as model:
            t.bot.handle(t.update('Бубус, привет!', user=7, number=3))
            job = t.bot.jobs.get_nowait()
            self.assertTrue(job['greeting'])
            t.bot.process_job(job)
            self.assertEqual(len(t.telegram.sent), 1)
            self.assertIn('Приветствий без вызова модели: 1', quality_report(t.store, -100))
            model.assert_not_called()
            t.bot.handle(t.update('Бубус, здарова', user=7, number=4))
            self.assertTrue(t.bot.jobs.empty())
        t.store.set('request:-100', 0)
        update = t.update('Бубус, привет!', user=8, number=5)
        update['message']['reply_to_message'] = dict(message_id=2, text='Матч', **{'from': {'id': 7}})
        t.bot.handle(update)
        self.assertFalse(t.bot.jobs.get_nowait()['greeting'])

    def test_speakers_are_local_to_window(self):
        rows = [dict(id=i, human=uid != 99, user_id=uid, timestamp=123, text='текст')
                for i, uid in enumerate((78912, 99, 12345, 78912))]
        data = activity_context(rows)
        self.assertEqual([r['speaker'] for r in data], [1, 'bot', 2, 1])
        self.assertEqual(set(data[0]), {'id', 'speaker', 'text'})
        self.assertEqual(activity_context(rows[2:])[0]['speaker'], 1)
