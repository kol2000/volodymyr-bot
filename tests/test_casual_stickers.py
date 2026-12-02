import unittest,sqlite3,json,contextlib
from datetime import datetime
from zoneinfo import ZoneInfo
from casual_stickers import choose,KEY,SET_NAME
class Store:
 def __init__(self):
  self.conn=sqlite3.connect(':memory:');self.conn.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)')
  self.data={'chat_id':-100,KEY:dict(enabled=True,set_name=SET_NAME,stickers=[{'file_id':'a'},{'file_id':'b'}])}
 def get(self,k,d=None):return self.data.get(k,d)
 @contextlib.contextmanager
 def db(self):
  with self.conn:yield self.conn
class RNG:
 def random(self):return 0
 def choice(self,items):return items[-1]
class StickerTests(unittest.TestCase):
 def setUp(self):
  self.store=Store();self.job=dict(chat_id=-100,reply_to=2)
  self.now=datetime(2026,10,29,8,tzinfo=ZoneInfo('Europe/Moscow')).timestamp()
 def pick(self,delta=0,**kw):return choose(self.store,kw.pop('job',self.job),kw.pop('thoughtful',False),kw.pop('utility',None),RNG(),self.now+delta)
 def test_limit_spacing_and_no_immediate_repeat(self):
  previous=self.pick()
  self.assertIsNotNone(previous)
  self.assertIsNone(self.pick(2699))
  for i in range(1,12):
   current=self.pick(i*2700)
   self.assertIsNotNone(current)
   self.assertNotEqual(previous,current)
   previous=current
  self.assertIsNone(self.pick(12*2700))
  self.assertIsNotNone(self.pick(86400))
 def test_serious_utility_quotes_and_unaddressed_excluded(self):
  self.assertIsNone(self.pick(thoughtful=True))
  self.assertIsNone(self.pick(utility={'kind':'football'}))
  for fields in ({'reply_to':None},{'chat_id':-101},{'random_quote':True},{'response_control':'serious'},{'private':True},{'detailed':True}):
   self.assertIsNone(self.pick(job=dict(self.job,**fields)))
 def test_quota_survives_new_call_and_midnight_does_not_reset_pause(self):
  self.now=datetime(2026,10,29,23,45,tzinfo=ZoneInfo('Europe/Moscow')).timestamp()
  self.assertIsNotNone(self.pick())
  self.assertIsNone(self.pick(1800))
  self.assertIsNotNone(self.pick(2700))
 def test_disabled_is_noop(self):
  self.store.data[KEY]['enabled']=False
  self.assertIsNone(self.pick())

import test_bot as fixtures
from unittest.mock import patch
class StickerIntegrationTests(unittest.TestCase):
 setUp=fixtures.BotTests.setUp
 tearDown=fixtures.BotTests.tearDown
 update=fixtures.BotTests.update
 bind=fixtures.BotTests.bind
 manual_job=fixtures.BotTests.manual_job
 def test_sticker_replaces_text_without_learning_generated_answer(self):
  self.bind()
  sent={'chat':{'id':-100},'message_id':9988,'sticker':{'file_id':'a'}}
  with patch('casual_stickers.choose',return_value={'file_id':'a'}),patch('casual_stickers.send',return_value=sent) as send,patch.object(self.bot,'generate',return_value='ну ти даеш'):
   self.bot.process_job(self.manual_job())
  send.assert_called_once()
  with self.store.db() as db:
   row=db.execute('SELECT text,learnable,rateable,answer_mode FROM messages WHERE message_id=9988').fetchone()
  self.assertEqual(row,('[Бубус ответил стикером]',0,0,'sticker'))

