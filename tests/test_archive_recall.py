import tempfile
import unittest

from pathlib import Path
from contextlib import closing

from media_archive import connect
from archive_recognition import initialize_recognition
from archive_privacy import set_permission
from archive_recall import recall


class ArchiveRecallTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.path = Path(self.tmp.name) / "recall.sqlite3"
        self.chat = -1001234567890
        self.user = 123456

        initialize_recognition(self.path)

        with closing(connect(self.path)) as db:
            with db:
                for number, text in (
                    (100, "Свиноголовин потерял кепку"),
                    (-999965152, "Свиноголовин нашёл кепку")
                ):
                    db.execute("""
                        INSERT INTO archive_messages
                        (chat_id, message_id, timestamp,
                         sender_id, sender_name, text,
                         origin)
                        VALUES (?, ?, ?, ?, ?, ?,
                                'telegram_export')
                    """, (
                        self.chat, number, 1700000000,
                        "user123456", "Тестовый автор",
                        text
                    ))

    def allow(self):
        set_permission(
            self.chat, self.user,
            "history", True, self.path
        )

    def find(self, query="Свиноголовин"):
        return recall(
            self.chat, self.user, query, self.path
        )

    def test_default_deny(self):
        self.assertIn("ничего не найдено", self.find())

    def test_source_text(self):
        self.allow()
        result = self.find()

        self.assertIn("потерял кепку", result)
        self.assertIn("нашёл кепку", result)
        self.assertIn("Тестовый автор", result)

    def test_moscow_timezone(self):
        self.allow()
        self.assertIn(
            "15.11.2023 01:13", self.find()
        )

    def test_source_links(self):
        self.allow()
        result = self.find()

        self.assertIn(
            "https://t.me/c/1234567890/100",
            result
        )
        self.assertNotIn("/-999965152", result)

    def test_no_invented_memories(self):
        self.allow()

        self.assertIn(
            "ничего не найдено",
            self.find("несуществующееслово")
        )

    def test_revoked_access(self):
        self.allow()

        set_permission(
            self.chat, self.user,
            "history", False, self.path
        )

        self.assertIn("ничего не найдено", self.find())


if __name__ == "__main__":
    unittest.main()
