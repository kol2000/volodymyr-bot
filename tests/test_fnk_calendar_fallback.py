import unittest
from datetime import date
from unittest.mock import patch

import kulichki_football as fnk


DAY = date(2026, 12, 1)


def calendar(rows):
    return """
    <html><body>
    <h1>КАЛЕНДАРЬ ОНЛАЙН-ТРАНСЛЯЦИЙ ФУТБОЛЬНЫХ МАТЧЕЙ</h1>
    <table>
    """ + rows + """
    </table>
    <h2>АРХИВЫ ONLINE ТРАНСЛЯЦИЙ</h2>
    </body></html>
    """


def row(day="01.12.26", label="Барселона - Атлетико"):
    return f"""
    <tr>
        <td>{day}</td>
        <td>23:30</td>
        <td><a href="/trans/2026/26032-Test.htm">{label}</a></td>
        <td>Чемпионат Испании, 23-й тур.</td>
    </tr>
    """


class CalendarFallbackTests(unittest.TestCase):

    def test_today_match(self):
        matches = fnk.parse_calendar(calendar(row()), DAY)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["home"], "Барселона")
        self.assertEqual(matches[0]["away"], "Атлетико")
        self.assertEqual(matches[0]["clock"], "23:30")

    def test_empty_today_is_valid(self):
        matches = fnk.parse_calendar(
            calendar(row("02.12.26")), DAY
        )
        self.assertEqual(matches, [])

    def test_archived_result_is_excluded(self):
        html = calendar(
            row("02.12.26") +
            row(label="Барселона - Атлетико - 2:1")
        )
        self.assertEqual(fnk.parse_calendar(html, DAY), [])

    def test_invalid_calendar_is_not_success(self):
        with self.assertRaises(fnk.FootballError):
            fnk.parse_calendar("<html>Broken</html>", DAY)

    def test_automatic_fallback(self):
        calls = []

        def fetch(url):
            calls.append(url)
            if "/trans/" in url:
                return calendar(row())
            return "<html>Homepage</html>"

        matches = fnk.fetch_daily_selection(fetch, DAY)
        self.assertEqual(len(matches), 1)
        self.assertEqual(len(calls), 2)
        self.assertIn("/trans/", calls[1])

    def test_other_errors_are_not_hidden(self):
        with patch.object(
            fnk, "parse_home",
            side_effect=fnk.FootballError("network_error")
        ):
            with self.assertRaisesRegex(
                fnk.FootballError, "network_error"
            ):
                fnk.fetch_daily_selection(lambda u: "", DAY)


if __name__ == "__main__":
    unittest.main()
