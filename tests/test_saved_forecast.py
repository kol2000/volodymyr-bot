import unittest
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime

from football_predictions import Predictions, request
from forecast_service import saved_for_fixture
from live_football import MOSCOW


class SavedForecast(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026,12,14,21,46,tzinfo=MOSCOW).timestamp()
        self.match = SimpleNamespace(id='sports:102866513', home='Халл', away='Тоттенхэм',
            competition='Чемпионат Англии', status='scheduled', kickoff=1797278400.0)
        self.row = dict(match_id=self.match.id, home=self.match.home, away=self.match.away,
            competition=self.match.competition, kickoff=self.match.kickoff, created=self.now-3600,
            method='v8_ensemble', score=[0,0])
        self.service = Predictions(SimpleNamespace(source=SimpleNamespace(
            prediction_matches=lambda d,q:[self.match])), clock=lambda:self.now)

    def test_text_and_button_use_same_record(self):
        with patch('forecast_report_selection.select',return_value=[self.row]), patch(
                'forecast_service.render',return_value='0:0') as render, patch(
                'forecast_service.build') as build, patch('forecast_service.register') as register:
            req=request('бубус дай прогноз на тоттенхем',addressed=True,now=self.now)
            self.assertEqual(self.service.answer(req),'0:0')
            self.assertEqual(req['_context']['match_id'],self.match.id)
            self.assertEqual(self.service.answer(dict(req,match_id=self.match.id)),'0:0')
            self.assertEqual(render.call_count,2)
            build.assert_not_called()
            register.assert_not_called()

    def test_safety(self):
        for change in (dict(away='Арсенал'),dict(kickoff=self.match.kickoff+1),
                       dict(method='legacy'),dict(competition='Кубок Англии'),dict(created=self.now+5)):
            with patch('forecast_report_selection.select',return_value=[dict(self.row,**change)]):
                self.assertIsNone(saved_for_fixture(self.match,'V8',self.now))
        with patch('forecast_report_selection.select',return_value=[self.row,self.row]):
            self.assertIsNone(saved_for_fixture(self.match,'V8',self.now))
        with patch('forecast_report_selection.select',return_value=[self.row]):
            self.assertIsNone(saved_for_fixture(self.match,'V8',self.match.kickoff))
            self.match.status='live'
            self.assertIsNone(saved_for_fixture(self.match,'V8',self.now))

    def test_verified_alias_and_source_change(self):
        with patch('forecast_report_selection.select',return_value=[dict(self.row,match_id='fnk:123',home='Халл Сити')]):
            self.assertEqual(saved_for_fixture(self.match,'V8',self.now)['score'],[0,0])
