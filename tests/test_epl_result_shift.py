import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch
from football_europe_adapter_v3 import confirmed_epl_date


class EPLDateTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(competition='EPL', home='Nottingham Forest', away='Everton',
                        date='2026-12-19', schedule_status='DISCOVERED',
                        state_status='STATE_UNAVAILABLE', kickoff_verified=False)
        self.day = date(2026,12,20)
        self.now = datetime(2026,12,26,tzinfo=timezone.utc)
        self.record = dict(competition='Чемпионат Англии',home='Ноттингем Форест',
                           away='Эвертон',kickoff=1797775200)
        self.result = dict(source='https://www.espn.com/soccer/match/_/gameId/401879198',
                           score_90=[2,1],checked=1797784802)
        for name,value in [
                ('forecast_notifications.confirmed',self.result),
                ('forecast_report_selection.select',[self.record]),
                ('football_soccer365_v8_mapping_v1.load_mapping',{'EPL':{}})]:
            p=patch(name,return_value=value)
            p.start()
            self.addCleanup(p.stop)
        p=patch('football_forecast_v8_single.mapped_team',
                side_effect=lambda _,name:{'Ноттингем Форест':'Nottingham Forest','Эвертон':'Everton'}[name])
        p.start()
        self.addCleanup(p.stop)

    def accepted(self,**changes):
        return confirmed_epl_date(dict(self.row,**changes),self.day,(2,1),now=self.now)

    def test_exact(self):
        self.assertTrue(self.accepted())
        self.assertEqual(self.row['date'],'2026-12-19')

    def test_calendar_boundaries(self):
        for change in (dict(date='2026-12-16'),dict(kickoff_verified=True),
                       dict(state_status='RESULT_REPORTED'),dict(home_score=1),
                       dict(competition='LaLiga'),dict(kickoff_candidate_utc='known'),
                       dict(home='Everton',away='Nottingham Forest')):
            self.assertFalse(self.accepted(**change))

    def test_evidence(self):
        for change in (dict(score_90=[1,2]),dict(checked=self.record['kickoff']),
                       dict(source='https://unrelated.test'),dict(verified_kickoff=1)):
            with patch.dict(self.result,change):
                self.assertFalse(self.accepted())
        for records in ([],[self.record,self.record],[dict(self.record,kickoff=1797775200-86400)]):
            with patch('forecast_report_selection.select',return_value=records):
                self.assertFalse(self.accepted())
        with patch('forecast_notifications.confirmed',return_value=None):
            self.assertFalse(self.accepted())
