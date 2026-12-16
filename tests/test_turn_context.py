import json
import unittest
from unittest.mock import patch

import test_conversation_features as fixtures
import turn_context as turns
import situational_activity
from panel_settings import SettingsDB


class TurnTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.ConversationTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.bot, self.store = self.f.bot, self.f.store
        self.chat = -100123

    def session(self, question='Расскажи про Спартак', answer='Это футбольный клуб.', user=7, mid=100):
        response = self.f.bot_message(answer, mid, question)
        self.store.remember_session(self.chat, user, mid)
        return response

    def submit(self, text, n=110, user=7, reply=None):
        self.bot.handle(self.f.update(text, n, user, reply))
        return self.bot.jobs.get_nowait()

    def request(self, job):
        with patch('bot.http_json', return_value=self.f.model('Причина в наклоне земной оси.')) as model:
            self.bot.generate(job)
        messages = model.call_args_list[0].args[1]['messages']
        return messages[0]['content'], json.loads(messages[1]['content'])

    def test_simultaneous_individual_threads(self):
        self.session('Почему зимой холодно?', 'Из-за наклона земной оси.')
        self.session(user=8, mid=101)
        first = self.submit('А почему летом наоборот?')
        second = self.submit('Я про гладиатора.', 111, 8)
        self.assertEqual((first['dialogue_id'], second['dialogue_id']), (100, 101))
        hint, winter = self.request(first)
        self.assertIn('новые условия', hint)
        self.assertIn('зимой', str(winter['dialogue']))
        self.assertNotIn('Спартак', str(winter['dialogue']))
        hint, gladiator = self.request(second)
        self.assertIn('поправка', hint)
        self.assertIn('Спартак', str(gladiator['dialogue']))
        self.assertNotIn('зимой', str(gladiator['dialogue']))
        self.assertFalse(gladiator['live_context'])

    def test_quoted_other_bot_and_mention(self):
        self.session()
        for i, text in enumerate(['@other_bot а почему?', 'Он написал «@parody_bot объясни»',
                                  'Бубус сказал что будет дождь', 'Бубус не отвечает на мои вопросы',
                                  'Кто видел Бубуса?', 'Да кто ж этого не знает?']):
            self.bot.handle(self.f.update(text, 120+i))
            self.assertTrue(self.bot.jobs.empty(), text)
        self.assertTrue(self.submit('Как дела, Бубус?', 190)['thoughtful'])

    def test_reply_to_someone_else_does_not_activate_old_thread(self):
        self.session()
        update = self.f.update('А почему?', 130)
        update['message']['reply_to_message'] = {'message_id': 10, 'from': {'id': 8}, 'text': 'Другая тема'}
        self.bot.handle(update)
        self.assertTrue(self.bot.jobs.empty())
        self.assertTrue(self.bot.utility_jobs.empty())

    def test_reset_survives_next_turn(self):
        reply = self.session()
        job = self.submit('Бубус, теперь другой вопрос: почему небо синее?', reply=reply)
        self.assertIsNone(job['dialogue_id'])
        self.assertFalse(job['quoted_message'])
        self.assertNotIn('Спартак', str(self.store.dialogue(self.chat, 110)))
        self.assertNotIn('Спартак', str(self.request(job)[1].get('dialogue')))

    def test_clarify_without_owner_context(self):
        self.session(user=8)
        job = self.submit('Бубус, а он?')
        with patch('bot.http_json') as call:
            self.assertIn('ком', self.bot.generate(job))
            call.assert_not_called()

    def test_pending_correction_not_mixed(self):
        job = self.submit('Бубус, расскажи про Спартак')
        self.bot.handle(self.f.update('Я про гладиатора.', 111))
        self.assertEqual(job['request_updates'], ['Бубус, расскажи про Спартак'])
        self.assertEqual(job['text'], 'Я про гладиатора.')
        self.assertTrue(self.bot.jobs.empty())

    def test_rejected_answer_removed_and_contradiction_retried(self):
        reply = self.session()
        job = self.submit('Я про гладиатора.', reply=reply)
        with patch('bot.http_json', side_effect=[
                self.f.model('Спартак — не гладиатор. Он был рабом-гладиатором.'),
                self.f.model('Спартак возглавил восстание рабов.')]) as model:
            answer = self.bot.generate(job)
        self.assertIn('восстание', answer)
        self.assertEqual(job['_rejections'], ['contradictory_correction'])
        self.assertNotIn('футбольный клуб', str(model.call_args_list[0]))
        self.assertFalse(turns.contradicts_correction('Я про гладиатора', 'Это не футболист. Он гладиатор.'))

    def test_panel_and_automatic_filter(self):
        settings = SettingsDB(self.store.path)
        before = settings.read()
        self.assertFalse(before['settings']['smart_replies'])
        settings.save({'smart_replies':True}, before['revision'])
        self.assertEqual(settings.read()['settings']['respond_questions'], before['settings']['respond_questions'])
        self.assertTrue(self.store.get('smart_replies'))
        self.store.add_message(self.f.update('У нас похороны', 130)['message'])
        with patch.object(situational_activity, 'evaluate') as model:
            self.assertFalse(situational_activity.prepare(self.bot, dict(chat_id=self.chat)))
            model.assert_not_called()
        self.assertTrue(self.submit('Бубус, объясни, почему идёт дождь?', 131)['thoughtful'])

    def test_utf16_quote_and_intent(self):
        text = '😀 @parody_bot объясни'
        self.assertNotIn('@', turns.visible_text({'text':text,'entities':[
            dict(type='blockquote', offset=3, length=11)]}, text))
        self.assertIn('отрицание', turns.guidance('Я не ходил в кино'))
        self.assertIn('События', turns.guidance('Он написал «я вчера был в кино»'))
        self.assertIn('ирония', turns.guidance('Ну да, конечно, гений 🙃'))
        self.assertTrue(turns.avoid_auto('Да кто ж этого не знает?'))
        self.assertFalse(turns.avoid_auto('А почему летом наоборот?'))

    def test_rhetorical_filter_respects_explicit_call(self):
        self.store.set('smart_replies', True)
        reply = self.session()
        self.bot.handle(self.f.update('Да кто ж этого не знает?', 104, reply=reply))
        self.assertTrue(self.bot.jobs.empty())
        self.assertEqual(self.submit('Бубус, да кто ж этого не знает?', reply=reply)['dialogue_id'], 100)

    def test_quoted_story_and_negation_reach_the_model(self):
        job = self.submit('Бубус, он написал «я не ходил в кино». Кто это сказал?')
        hint, data = self.request(job)
        self.assertIn('чужие слова', hint)
        self.assertIn('отрицание', hint)
        self.assertIn('не ходил', data['current_request'])
