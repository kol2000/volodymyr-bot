import unittest

from soccer365_football import valid_url


class Soccer365NumberedURLsTests(unittest.TestCase):

    def test_numbered_match_and_game_urls(self):

        for prefix in (
            "match", "match1", "match2",
            "game", "game1", "game2", "game123",
        ):
            with self.subTest(prefix=prefix):

                self.assertTrue(valid_url(
                    "https://soccer365.ru/live/"
                    + prefix + "-foo/"
                ))

    def test_foreign_host_rejected(self):

        self.assertFalse(valid_url(
            "https://other.invalid/live/game1-foo/"
        ))

    def test_fake_domain_rejected(self):

        self.assertFalse(valid_url(
            "https://soccer365.ru.other.invalid/live/game1-foo/"
        ))

    def test_http_rejected(self):

        self.assertFalse(valid_url(
            "http://soccer365.ru/live/game1-foo/"
        ))

    def test_invalid_prefix_rejected(self):

        for prefix in ("game0", "game1234", "other1"):

            self.assertFalse(valid_url(
                "https://soccer365.ru/live/"
                + prefix + "-foo/"
            ))

    def test_numeric_match_card_preserved(self):

        self.assertTrue(valid_url(
            "https://soccer365.ru/games/2549416/"
        ))


if __name__ == "__main__":
    unittest.main()
