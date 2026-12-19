import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import desktop_reader as reader


class AlbumQueue(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        out=self.root/'output'
        out.mkdir()
        patches=patch.multiple(reader,REQUESTS=self.root,OUTPUT=out)
        patches.start()
        self.addCleanup(patches.stop)
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE match_album_trials(chat_id,message_id,source,status);
            CREATE TABLE messages(chat_id,message_id,body);
            INSERT INTO match_album_trials VALUES(1,2,'idmanvideo/8502','attached');
            INSERT INTO messages VALUES(1,2,'Видео голов: https://t.me/idmanvideo/8502');
        """)
        for n in (8505,8506,8507):
            (self.root/f'idmanvideo-{n}.json').write_text(json.dumps(dict(source=f'idmanvideo/{n}',caption='match')))
            (out/f'idmanvideo-{n}.status.json').write_text('{"result":"caption_not_visible"}')

    def archive(self,caption='match'):
        return reader.archive_attached_album(self.db,1,2,'idmanvideo/8502',caption,
            [(8505,'https://video'),(8506,'https://video'),(8507,'desktop-reader:link')])

    def test_only_confirmed_public_clips_once(self):
        self.assertEqual(self.archive(),[8505,8506])
        self.assertTrue((self.root/'idmanvideo-8507.json').exists())
        self.assertEqual(len(list((self.root/'resolved').glob('*.json'))),2)
        self.assertEqual(self.archive(),[])

    def test_unconfirmed_or_partial(self):
        self.assertEqual(self.archive('different'),[])
        for status in ('editing','uncertain'):
            self.db.execute('UPDATE match_album_trials SET status=?',(status,))
            self.assertEqual(self.archive(),[])
        self.db.execute("UPDATE match_album_trials SET status='attached'")
        self.db.execute("UPDATE messages SET body='Неполная нарезка'")
        self.assertEqual(self.archive(),[])

    def test_active_and_verified_untouched(self):
        (reader.OUTPUT/'idmanvideo-8505.status.json').unlink()
        (reader.OUTPUT/'idmanvideo-8506.mp4').touch()
        self.assertEqual(self.archive(),[])
