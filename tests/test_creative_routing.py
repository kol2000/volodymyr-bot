import unittest
import bot
from conversation import banter_request
from question_answers import thoughtful_request,short_topic_clarification
class RoutingTests(unittest.TestCase):
 def test_creative(self):
  for s in ('го шутить шутку про брата Бубуса','пошути про сервер','расскажи шутку про Nvidia','где брат Бубус?'):
   with self.subTest(s=s):
    self.assertTrue(banter_request(s));self.assertFalse(thoughtful_request(s));self.assertFalse(bot.Bot.is_thoughtful(dict(text=s,thoughtful=True,automatic=False)))
 def test_factual(self):
  for s in ('где мой брат?','почему сервер завис?','без приколов почему сервер завис?','он сказал «пошути про сервер» что это значит?'):
   with self.subTest(s=s):self.assertFalse(banter_request(s))
 def test_chips(self):
  self.assertTrue(short_topic_clarification('шо на чипи Nvidia'))
  for s in ('сколько стоит Nvidia RTX 5090?','как работают чипы Nvidia?','пошути про чипы Nvidia'):
   self.assertIsNone(short_topic_clarification(s))
