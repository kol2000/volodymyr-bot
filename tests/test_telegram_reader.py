import unittest
from datetime import datetime,timezone
from types import SimpleNamespace
from dataclasses import replace
from unittest.mock import patch
from telegram_reader_worker import validate_message,ReaderError
from goal_videos import VideoError
import test_goal_videos as fixtures
class ReaderValidationTests(unittest.TestCase):
 def test_identity_and_limits(self):
  expected=dict(post_id=1,timestamp=1000,text='Гол!')
  m=SimpleNamespace(id=1,date=datetime.fromtimestamp(1000,timezone.utc),message='Гол!',noforwards=False,grouped_id=None,video=SimpleNamespace(size=100,mime_type='video/mp4'))
  validate_message(m,expected)
  for key,value in [('id',2),('message','Другой гол'),('noforwards',True),('grouped_id',33),('video',None),('video',SimpleNamespace(size=300*1024*1024,mime_type='video/mp4'))]:
   obj=SimpleNamespace(**vars(m));setattr(obj,key,value)
   with self.subTest(key=key),self.assertRaises(ReaderError):validate_message(obj,expected)
class ReaderWorkerTests(unittest.TestCase):
 setUp=fixtures.VideoFixture.setUp
 tearDown=fixtures.VideoFixture.tearDown
 queue=fixtures.VideoFixture.queue
 row=fixtures.VideoFixture.row
 poll=fixtures.VideoFixture.poll
 def prepare(self):
  self.queue();self.source.recent=lambda:[]
  self.source.unavailable=[(replace(self.clip,url=''),'public_media_too_big')]
 def test_missing_login_keeps_pending(self):
  self.prepare()
  with patch('telegram_reader.ready',return_value=False):self.poll()
  self.assertEqual(self.edits,[])
  self.assertEqual(self.row()[-1],'pending')
 def test_reader_uses_same_edit_and_dedup_queue(self):
  self.prepare()
  with patch('telegram_reader.ready',return_value=True),patch('telegram_reader.download',return_value=fixtures.MP4) as download:
   self.poll();self.poll()
  download.assert_called_once();self.assertEqual(len(self.edits),1)
  self.assertEqual(self.row()[-1],'attached')
 def test_reader_failure_does_not_mark_as_sent(self):
  self.prepare()
  with patch('telegram_reader.ready',return_value=True),patch('telegram_reader.download',side_effect=VideoError('reader_flood_wait')):
   self.poll()
  self.assertEqual(self.edits,[]);self.assertEqual(self.row()[-1],'pending')
