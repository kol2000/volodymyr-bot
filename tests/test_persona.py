import os
import time
import unittest
from unittest.mock import patch

import persona
import test_bot
from conversation import dialogue_tone


def choose(text, mode='auto', level='normal'):
    job = dict(text=text)
    persona.select(job, mode, level, dialogue_tone(text))
    return job


class Choices(unittest.TestCase):
    def test_auto(self):
        for text, expected in [('Вероятность гола 40%', 'analyst'), ('Вот это гооол!', 'commentator'),
                               ('Как работает термос?', 'expert'), ('Я проспал', 'ironic'),
                               ('Поворчи про пробки', 'angry'), ('мне плохо', 'calm')]:
            self.assertEqual(choose(text)['_persona'], expected, text)

    def test_manual(self):
        rewrite = dict(text='Объясни', response_control='serious')
        persona.select(rewrite,'angry','high','conversational')
        self.assertEqual(rewrite['_persona'],'calm')
        for mode in persona.STYLES:
            self.assertEqual(choose('Матч', mode)['_persona'], mode)
            self.assertEqual(choose('Без приколов, ответь', mode)['_persona'], 'calm')
        self.assertEqual(choose('он сказал «без приколов»', 'angry')['_persona'], 'angry')

    def test_grounded_comment_and_serious_tone(self):
        job = choose('Вот это сейв!')
        for answer in ('Вытянул ногу!', 'Так и осталось 1:0', 'Ето не пенальти а фантастика!'):
            self.assertEqual(persona.problem(answer, job, []),'unsupported_detail')
        self.assertIsNone(persona.problem('Какой же сейв!',job,[]))
        self.assertIsNone(persona.problem('Голос сорвал от такого сейва!',job,[]))
        job = choose('У меня умер друг','angry')
        self.assertTrue(persona.problem('Сожалею deeply',job,[]))
        self.assertIsNone(persona.problem('Очень жаль',job,[]))

    def test_caps(self):
        for mode, cap in [('expert','low'),('analyst','off'),('calm','off'),('angry','high')]:
            self.assertEqual(choose('тест',mode,'high')['_sarcasm'], cap)
            self.assertEqual(choose('тест',mode,'off')['_sarcasm'], 'off')

    def test_empty_insult_and_repetition(self):
        job = choose('опять опоздал', 'angry')
        self.assertTrue(persona.problem('ну ти и тормоз!', job, []))
        self.assertTrue(persona.problem('ну ти и тормоз на завтраке', job, []))
        self.assertIsNone(persona.problem('будильник тоже взял выходной',job,[]))
        self.assertTrue(persona.problem('а будильник опять в отпуске',job,
                         ['сосед опять в отпуске','кот опять в отпуске']))


class Dialogue(unittest.TestCase):
    def setUp(self):
        self.t = test_bot.BotTests()
        with patch.dict(os.environ, BUBUS_AI_ROUTE_DIALOGUE='1'):
            self.t.setUp()
        self.addCleanup(self.t.tearDown)
        self.t.bind()
        self.t.store.set('reply_tone','angry')

    def prompt(self,text):
        job = self.t.manual_job(text=text,user_id=7)
        with patch('bot.find_examples',return_value=[]), patch('bot.http_json',return_value={
                'message':{'content':'всё хорошо а ти как'}}) as call:
            self.t.bot.generate(job)
        return call.call_args_list[0].args[1]['messages'][0]['content']

    def test_virtual_mood(self):
        self.t.store.set('reply_tone','ironic')
        self.t.store.set('virtual_mood','good')
        self.assertIn('оптимизмом',self.prompt('Бубус, как дела?'))
        self.assertNotIn('оптимизмом',self.prompt('Бубус, как работает термос?'))
        self.assertNotIn('оптимизмом',self.prompt('Бубус, мне очень плохо'))

    def test_panel_length(self):
        self.t.store.set('answer_length','brief')
        self.assertIn('одном-двух',self.prompt('Бубус, как работает термос?'))

    def test_short_and_individual(self):
        self.assertIn('Ворчи',self.prompt('Бубус, как дела?'))
        self.t.store.set('calm_until:-100:7',time.time()+300)
        self.assertIn('тепло',self.prompt('Бубус, как дела?'))

    def test_detailed(self):
        self.t.store.set('reply_tone','expert')
        self.assertIn('объясни причину',self.prompt('Бубус, как работает термос?'))

    def test_no_intervention(self):
        job = self.t.manual_job(text='у меня умер друг',automatic=True)
        with patch('bot.http_json') as call:
            self.assertEqual(self.t.bot.generate(job),'__SILENCE__')
            call.assert_not_called()
