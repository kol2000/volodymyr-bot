import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from common import APIError
from youtube_telegram import Publisher


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'part-000.mp4'
        self.data=b'video-data'*20000;self.path.write_bytes(self.data)
        self.connection=Mock();self.response=self.connection.getresponse.return_value
        self.response.status=200
        self.response.read.return_value=json.dumps(dict(ok=True,result=dict(message_id=7,video={'file_id':'test'},chat={'id':-100}))).encode()
        self.patcher=patch('youtube_telegram.http.client.HTTPSConnection',return_value=self.connection)
        self.patcher.start();self.addCleanup(self.patcher.stop)
        self.publisher=Publisher('synthetic',-100)
        self.info=dict(duration=12.3,width=640,height=360)

    def send(self):
        return self.publisher.video(self.path,'Голы ⚽',self.info,reply_to=3)

    def test_streamed_body_length_and_reply(self):
        self.info['caption_entities']=[dict(type='bold',offset=0,length=4)]
        self.assertEqual(self.send()['message_id'],7)
        body=b''.join(c.args[0] for c in self.connection.send.call_args_list)
        headers={c.args[0]:c.args[1] for c in self.connection.putheader.call_args_list}
        self.assertEqual(int(headers['Content-Length']),len(body))
        self.assertIn(self.data,body)
        self.assertIn(b'"message_id": 3',body)
        self.assertIn(b'"type": "bold"',body)
        self.connection.close.assert_called_once()

    def test_rate_limit_retains_retry_after(self):
        self.response.status=429
        self.response.read.return_value=b'{"ok":false,"error_code":429,"parameters":{"retry_after":120}}'
        with self.assertRaises(APIError) as caught:self.send()
        self.assertEqual(caught.exception.code,429)
        self.assertEqual(caught.exception.retry_after,120)

    def test_timeout_not_retried_and_closed(self):
        self.connection.getresponse.side_effect=TimeoutError()
        with self.assertRaises(APIError) as caught:self.send()
        self.assertEqual(caught.exception.code,0)
        self.connection.getresponse.assert_called_once();self.connection.close.assert_called_once()

    def test_wrong_chat_response_is_uncertain(self):
        self.response.read.return_value=b'{"ok":true,"result":{"message_id":7,"video":{"file_id":"x"},"chat":{"id":-200}}}'
        with self.assertRaises(APIError) as caught:self.send()
        self.assertEqual(caught.exception.code,0)


if __name__=='__main__':unittest.main()
