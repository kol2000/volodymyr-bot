import unittest
from copy import deepcopy
from forecast_service import render, VERSION


class FormattingTests(unittest.TestCase):
    def setUp(self):
        self.record=dict(schema=VERSION,method='v8_ensemble',market='90_minutes_1x2',
            home='Тоттенхэм',away='Фулхэм',competition='Чемпионат Англии',
            score=[0,0],probabilities=[.392,.326,.282],created=1,kickoff=1800000000,
            production_eligible=False,expected_goals={'home':1.12,'away':.89},
            over={'1.5':.608,'2.5':.326},btts=.408,message='old plain text')

    def test_outcome_comes_from_probabilities_not_exact_score(self):
        before=deepcopy(self.record)
        text=render(self.record)
        self.assertIn('Вероятний исход: <b>победа Тоттенхэм</b>',text)
        self.assertIn('Вероятний счёт: <b>0:0</b>',text)
        self.assertIn('<b>39,2%</b>',text)
        self.assertEqual(self.record,before)

    def test_footer_is_single_italic_line_including_delay(self):
        text=render(dict(self.record,data_delay_days=1,training_before='2026-12-01'))
        footer=text[text.index('<i>'):]
        self.assertNotIn('\n',footer)
        self.assertEqual(footer.count('<i>'),1)
        self.assertTrue(footer.endswith('</i>'))
        self.assertIn('V8.',footer)
        self.assertIn('2026-12-01',footer)

    def test_escape_names_and_competition(self):
        text=render(dict(self.record,home='A < B',away='C & D',competition='<league>'))
        self.assertIn('A &lt; B',text)
        self.assertIn('C &amp; D',text)
        self.assertNotIn('<league>',text)

    def test_draw_away_and_ties(self):
        for probs,expected in (([.2,.6,.2],'ничья'),([.1,.2,.7],'победа Фулхэм'),([.4,.2,.4],'равние шанси')):
            self.assertIn(expected,render(dict(self.record,probabilities=probs)))
