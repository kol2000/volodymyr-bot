import unittest
from html import escape

from football_rpl_verify_v2 import parse_matchcenter


class MatchcenterTests(unittest.TestCase):

    def setUp(self):

        self.expected = dict(
            round=16,
            date="2026-11-28",
            time="19:00",
            home="Baltika",
            away="Akhmat Grozny",
        )

        self.tokens = [
            "Чемпионат России. Премьер-лига",
            ". 16-й тур. 28 ноя, 19:00",
            "Ростех Арена",
            "(Калининград)",
            "Балтика",
            "Калининград",
            "Завершен",
            "1:0",
            "Ахмат",
            "Грозный",
            "Последние игры",
        ]

    def parse(self):

        raw = "".join(
            "<div>" + escape(value) + "</div>"
            for value in self.tokens
        ).encode("utf-8")

        return parse_matchcenter(raw, self.expected)

    def test_compact_header(self):

        self.assertEqual(self.parse(), "1:0")

    def test_standard_header(self):

        self.tokens.insert(10, "1-й тайм")

        self.assertEqual(self.parse(), "1:0")

    def test_zero_draw(self):

        self.tokens[7] = "0:0"

        self.assertEqual(self.parse(), "0:0")

    def test_wrong_home(self):

        self.tokens[4] = "Зенит"

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_wrong_away(self):

        self.tokens[8] = "Спартак"

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_wrong_city(self):

        self.tokens[9] = "Москва"

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_live_status(self):

        self.tokens[6] = "Идет"

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_wrong_round(self):

        self.expected["round"] = 17

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_wrong_date(self):

        self.expected["date"] = "2026-11-29"

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_wrong_time(self):

        self.expected["time"] = "18:00"

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_invalid_score(self):

        self.tokens[7] = "—"

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_ambiguous_headers(self):

        self.tokens += list(self.tokens)

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_unrelated_score(self):

        self.tokens[7] = "Нет результата"
        self.tokens.extend(["Ростов", "3:0", "Зенит"])

        with self.assertRaises(RuntimeError):
            self.parse()

    def test_broken_compact_header(self):

        self.tokens.insert(6, "Посторонний элемент")

        with self.assertRaises(RuntimeError):
            self.parse()


if __name__ == "__main__":
    unittest.main()
