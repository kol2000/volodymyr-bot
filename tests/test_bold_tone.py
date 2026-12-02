import unittest
from conversation import banter_request
from bot import Bot
class BoldToneTests(unittest.TestCase):
 def test_screenshot_banter(self):
  for text in ('ебучие сосатки!','бубус испортилса','Почему он политкоректен Это ненастоящий бубус','Что скажешь про Януковича, стал бы его зятем?'):
   with self.subTest(text=text):
    self.assertTrue(banter_request(text));self.assertFalse(Bot.is_thoughtful(dict(text=text,thoughtful=True,automatic=False)))
 def test_real_questions_and_stop(self):
  for text in ('почему сервер бля завис?','сколько лет Януковичу?','без приколов почему он политкорректен','объясни слово политкорректный','Мой брат стал его зятем в 2015 году. Когда они поженились?'):
   with self.subTest(text=text):self.assertFalse(banter_request(text))
