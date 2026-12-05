import unittest
from football_rpl_se_calendar_v1 import parse_matches


class CalendarStatusTests(unittest.TestCase):
    def parse(self, status):
        return parse_matches([dict(text=t, href=None) for t in
            ['5 декабря 15:15', status, 'Родина', '6', ':', '3', 'ЦСКА']])[0]

    def test_halves_are_live_not_finished(self):
        for status in ('Идет 1-й тайм', 'Идет 2-й тайм', 'Идёт 1-й тайм', 'Идёт 2-й тайм'):
            with self.subTest(status=status):
                row = self.parse(status)
                self.assertEqual(row['status'], 'Идет')
                self.assertIsNone(row['score'])
                self.assertIsNone(row['url'])

    def test_existing_live_and_break_preserved(self):
        for status in ('Идет', 'Идёт', 'Перерыв', 'Не начался'):
            self.assertEqual(self.parse(status)['status'], status)

    def test_unknown_status_still_rejected(self):
        for status in ('Идет 3-й тайм', 'Идет проверка VAR', 'Отменён', 'Матч перенесён'):
            with self.subTest(status=status), self.assertRaisesRegex(RuntimeError, 'Unknown status'):
                self.parse(status)

    def test_final_still_requires_verified_score_links(self):
        with self.assertRaisesRegex(RuntimeError, 'Score links mismatch'):
            self.parse('Завершен')
