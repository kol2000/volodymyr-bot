import json
import time
import unittest
from unittest.mock import Mock, patch

import humor_context as humor
from conversation import dialogue_tone
import test_conversation_features as fixtures


class HumorTests(unittest.TestCase):
    setUp = fixtures.ConversationTests.setUp
    tearDown = fixtures.ConversationTests.tearDown
    bot_message = fixtures.ConversationTests.bot_message
    model = fixtures.ConversationTests.model

    def job(self, **extra):
        return dict(chat_id=-100123, text='Пошути про эти пять минут',
                    reply_to=200, automatic=False, queued_at=time.time(),
                    user_id=7, **extra)

    def test_explicit_chain_reaches_model_without_crowd(self):
        self.bot_message('Тогда до завтра', question='Я на пять минут', mode='parody')
        self.store.add_message(dict(chat={'id':-100123}, message_id=101,
            date=time.time(), text='Посторонняя тема про сервер', **{'from':{'id':8}}))
        with patch('bot.http_json', return_value=self.model('Пять минут по календарю')) as call:
            self.bot.generate(self.job(dialogue_id=100))
        data=json.loads(call.call_args.args[1]['messages'][1]['content'])
        self.assertEqual(data['live_context'], [])
        self.assertIn('до завтра', json.dumps(data['reply_context'],ensure_ascii=False))
        self.assertNotIn('сервер', json.dumps(data,ensure_ascii=False))

    def test_chain_does_not_cross_chats(self):
        self.bot_message('Секрет чужого диалога')
        data=humor.reply_context(self.store,dict(chat_id=-999,dialogue_id=100))
        self.assertEqual(data, {})

    def test_fresh_call_discards_chain_and_quote(self):
        store=Mock()
        self.assertEqual(humor.reply_context(store,self.job(dialogue_id=100,quoted_message='old'),True),{})
        store.dialogue.assert_not_called()

    def test_context_is_bounded(self):
        store=Mock()
        store.dialogue.return_value=[dict(speaker='x'*100,text='z'*1000,human=True)]*8
        data=humor.reply_context(store,self.job(dialogue_id=100,quoted_message='a'*1000))
        self.assertEqual(len(data['dialogue']),4)
        self.assertEqual(len(data['dialogue'][0]['text']),450)
        self.assertEqual(len(data['quoted_message']),700)
        self.assertEqual(humor.recent_phrases(['ето ти первый', 'ето ти второй', 'другая тема']), ['ето ти'])

    def test_repeated_opening_not_first_occurrence(self):
        previous=['ето ти нежний стал','ето ти опять балбес']
        self.assertEqual(humor.style_problem('ето ти сам потерял','пошути',previous),'repeated_banter_opening')
        self.assertIsNone(humor.style_problem('ето ти сам потерял','пошути',previous[:1]))
        self.assertIsNone(humor.style_problem('ето ти сам потерял','повтори это',previous))

    def test_preface_but_not_explicit_quote(self):
        self.assertEqual(humor.style_problem('Вот шутка: пять минут','пошути'),'humor_meta_preface')
        self.assertIsNone(humor.style_problem('Вот шутка','процитируй: вот шутка'))

    def test_stop_teasing_tone(self):
        for request in ('Мне сейчас не до шуток','Не подкалывай','Без шуток'):
            self.assertEqual(dialogue_tone(request),'calm')

    def test_live_context_excludes_old_and_later_messages(self):
        now=time.time()
        for number, age, text in ((10,1200,'старый разговор'),(11,60,'свежая реплика'),(201,-20,'будущий ответ')):
            self.store.add_message(dict(chat={'id':-100123},message_id=number,
                date=now-age,text=text,**{'from':{'id':8}}))
        with patch('bot.http_json',return_value=self.model('Пять минут по календарю')) as call:
            self.bot.generate(self.job())
        data=json.loads(call.call_args.args[1]['messages'][1]['content'])
        text=json.dumps(data['live_context'],ensure_ascii=False)
        self.assertIn('свежая реплика',text)
        self.assertNotIn('старый разговор',text)
        self.assertNotIn('будущий ответ',text)

    def test_style_failure_does_not_add_unlimited_calls(self):
        with patch('bot.http_json',return_value=self.model('Вот шутка: пять минут')) as call:
            self.assertIsNone(self.bot.generate(self.job()))
        self.assertEqual(call.call_count,2)

    def test_meta_preface_repaired_with_existing_retry(self):
        with patch('bot.http_json',side_effect=[self.model('Вот шутка: пять минут'),
                                               self.model('Пять минут по календарю')]) as call:
            answer=self.bot.generate(self.job())
        self.assertTrue(answer)
        self.assertEqual(call.call_count,2)
        data=json.loads(call.call_args.args[1]['messages'][1]['content'])
        self.assertEqual(data['previous_failure'],'humor_meta_preface')
