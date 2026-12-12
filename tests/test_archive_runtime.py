import json
import subprocess
import sys
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from archive_privacy import delete_participant, set_permission
from archive_recognition import initialize_recognition, enqueue, claim, complete
from archive_runtime import Runtime, answer, sync_exports
from archive_search import search
from bot import Bot
from media_archive import connect


class ArchiveIntegration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'archive.sqlite3'
        initialize_recognition(self.path)
        self.chat = -1001234567890
        self.bot = bot = Bot.__new__(Bot)
        bot.config = {'owner_id': 9}
        bot.username = 'testbot'
        bot.archive_enabled = True
        bot.archive_database = self.path
        bot.archive_root = self.root
        bot.telegram = Mock()
        bot.notify = Mock()
        bot.store = {'chat_id': self.chat}
        bot.archive_runtime = Runtime(bot)

    def send(self, text, user=1, **extra):
        self.bot.handle({'message': {
            'message_id': 81, 'date': int(time.time()),
            'chat': {'id': self.chat, 'type': 'supergroup'},
            'from': {'id': user, 'first_name': 'Тест'}, 'text': text, **extra
        }})

    def prepare(self):
        self.send('/archive_history_on')
        set_permission(self.chat, 2, 'history', True, self.path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""INSERT INTO archive_messages
                (chat_id,message_id,timestamp,sender_id,text,origin)
                VALUES (?,12,1700000000,'user2','Синий велосипед','telegram_export')""",
                       (self.chat,))

    def test_extract_without_model(self):
        self.prepare()
        self.send('/archive_find@testbot велосипед')
        with patch('archive_runtime.choose') as model:
            self.bot.archive_runtime.reply()
            model.assert_not_called()
        result = self.bot.telegram.send.call_args.args[1]
        self.assertIn('Синий велосипед', result)
        self.assertIn('https://t.me/c/1234567890/12', result)

    def test_natural_question_revoked_while_ranking(self):
        self.prepare()
        self.send('Бубус, вспомни про велосипед')
        def revoke(*args):
            set_permission(self.chat, 2, 'history', False, self.path)
            return [0]
        with patch('archive_runtime.choose', side_effect=revoke) as model:
            self.bot.archive_runtime.reply()
            model.assert_called_once()
        self.assertNotIn('Синий велосипед', self.bot.telegram.send.call_args.args[1])

    def test_model_failure(self):
        self.prepare()
        with patch('archive_runtime.choose', side_effect=TimeoutError):
            self.assertIn('Синий велосипед', answer(self.chat, 1, 'велосипед', self.path, {}, True))

    def test_reject_sender_chat_foreign_bot_and_unbound_group(self):
        self.send('/archive_ask ключи', sender_chat={'id': -43})
        self.send('/archive_ask@otherbot ключи')
        self.send('/archive_find ключи', chat={'id': -42, 'type': 'group'})
        self.assertTrue(self.bot.archive_runtime.requests.empty())

    def test_visual_search_and_delete(self):
        self.prepare()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""INSERT INTO archive_media(message_row,media_type,relative_path,availability)
                          VALUES (1,'photo','test.jpg','available')""")
        enqueue(self.chat, self.path)
        job = claim(self.chat, self.path)
        self.assertTrue(complete(job, {'recognized_text': 'самокат'}, self.path))
        self.assertIn('Распознавание изображения', answer(self.chat, 1, 'самокат', self.path, {}, False))
        delete_participant(self.chat, 2, self.path)
        self.assertFalse(search(self.chat, 1, 'самокат', self.path))

    def test_import_only_when_needed_and_retry(self):
        export = self.root / 'import/test/result.json'
        export.parent.mkdir(parents=True)
        export.write_text(json.dumps({}))
        run = Mock()
        def sync():
            sync_exports(self.chat, self.path, self.root, run)
        sync()
        run.assert_not_called()
        self.send('/archive_history_on')
        run.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            sync()
        run.side_effect = None
        sync()
        self.send('/archive_history_on')
        sync()
        self.assertEqual(run.call_count, 2)
        self.send('/archive_history_on', user=2)
        sync()
        self.assertEqual(run.call_count, 3)

    @unittest.skipUnless(sys.platform == 'linux', 'POSIX WAL lock regression')
    def test_import_writer_preserves_parent_wal(self):
        with closing(connect(self.path)) as parent:
            with parent:
                parent.execute('CREATE TABLE checkpoint(value INTEGER)')
            with closing(connect(self.path)) as other:
                other.execute('SELECT * FROM checkpoint').fetchall()
            subprocess.run([sys.executable, '-c',
                            'import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); '
                            'db.execute("INSERT INTO checkpoint VALUES(1)"); db.commit(); db.close()',
                            str(self.path)], check=True)
            with parent:
                parent.execute('INSERT INTO checkpoint VALUES(2)')
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM checkpoint').fetchone()[0], 2)

    def test_live_is_separate_and_commands_are_not_indexed(self):
        from archive_live import capture
        self.send('/archive_history_on')
        msg = dict(chat={'id': self.chat, 'type': 'supergroup'}, message_id=16,
                   date=int(time.time()), text='велосипед')
        msg['from'] = {'id': 1}
        self.assertEqual(capture(msg, self.chat, self.path), 'no_permission')
        self.send('/archive_on')
        capture(msg, self.chat, self.path)
        self.assertEqual(len(search(self.chat, 1, 'велосипед', self.path)), 1)
        self.send('/archive_off')
        self.assertFalse(search(self.chat, 1, 'велосипед', self.path))
