import unittest
from unittest.mock import patch, Mock
from datetime import datetime
from dataclasses import replace
from live_football import Match, Goal, Football, FootballError, MOSCOW, PREFIX
from sports_identity import same_match
from sports_scoreboard import SportsScoreboard


class Store:
    def __init__(self):
        self.data = {'chat_id': 1}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


class Backup(unittest.TestCase):
    def setUp(self):
        self.day = datetime(2026, 12, 12, 18, tzinfo=MOSCOW)
        self.now = self.day.timestamp()+60
        self.fnk = Match('fnk:1', 'Чемпионат Англии, 15-й тур.', 'Ливерпуль',
                         'Лидс', self.day.timestamp(), 'scheduled', '', None, None, 'fnk')
        self.s = replace(self.fnk, id='sports:2', competition='Премьер-лига Англия (АПЛ) 2026/2027',
                         url='sports', source='Sports.ru', checked=self.now, status='live',
                         home_score=1, away_score=0, goals=(Goal('g', (1,0), '1′', 'Игрок', 'goal', ''),))
        self.store = Store()
        self.primary = Mock(last_error='')
        self.fetch = Mock(return_value='html')
        self.board = SportsScoreboard(self.store, self.primary, lambda:self.now,
                                      lambda:[self.s], self.fetch)

    def test_bundesliga_short_live_name_not_journal_alias(self):
        from soccer365_football import identity
        day=replace(self.s,competition='Бундеслига Германия 2026/2027',
                    home='Боруссия Менхенгладбах',away='Айнтрахт Франкфурт')
        live=replace(day,competition='Бундеслига Германия',home='Боруссия М',away='Айнтрахт Ф')
        self.assertTrue(same_match(day,live))
        self.assertFalse(same_match(day,replace(live,home='Боруссия Д')))
        self.assertNotEqual(identity(live.away),identity(day.away))

    def test_round_suffix_only(self):
        self.assertTrue(same_match(self.s, self.fnk))
        self.assertFalse(same_match(self.s, replace(self.fnk,competition='Чемпионат Англии, женщины')))
        self.assertFalse(same_match(self.s, replace(self.fnk,away='Челси')))

    def test_sports_before_soccer_unless_behind(self):
        soccer=replace(self.s,id='s365:42',source='Soccer365')
        self.primary.day.return_value=([soccer],self.now)
        for score, expected in [(1,'Sports.ru'),(0,'Soccer365')]:
            with patch('sports_scoreboard.parse_match',return_value=replace(self.s,home_score=score)):
                rows,_=self.board.day(self.day.date())
            self.assertEqual([(m.id,m.source) for m in rows],[(soccer.id,expected)])

    def test_stale_then_recovered(self):
        self.primary.day.return_value = ([self.fnk], self.now)
        with patch('sports_scoreboard.parse_match',return_value=self.s):
            rows,_ = self.board.day(self.day.date())
        self.assertEqual([(m.id,m.home_score) for m in rows],[('fnk:1',1)])
        self.primary.day.return_value = ([replace(self.fnk,status='live',home_score=1,away_score=0)], self.now)
        rows,_ = self.board.day(self.day.date())
        self.assertEqual([m.id for m in rows],['fnk:1'])
        self.fetch.assert_called_once()

    def test_captcha_then_primary_uses_same_identity(self):
        self.primary.day.side_effect = FootballError('captcha')
        with patch('sports_scoreboard.parse_match',return_value=self.s):
            rows,_ = self.board.day(self.day.date())
        self.assertEqual([m.id for m in rows],['sports:2'])
        self.store.set(PREFIX+'seen:1',{'sports:2':dict(status='live',score=[1,0],announced_score=[1,0])})
        self.primary.day.side_effect = None
        self.primary.day.return_value = ([replace(self.fnk,status='live',home_score=1,away_score=0)], self.now)
        rows,_ = self.board.day(self.day.date())
        self.assertEqual([m.id for m in rows],['sports:2'])

    def test_failure_backoff_and_recovery(self):
        self.primary.day.side_effect = TimeoutError()
        self.fetch.side_effect = [OSError(), 'html']
        for _ in range(2):
            with self.assertRaises(FootballError):
                self.board.day(self.day.date())
        self.assertEqual(self.fetch.call_count,1)
        self.now += 16
        with patch('sports_scoreboard.parse_match',return_value=replace(self.s,status='finished')):
            rows,_ = self.board.day(self.day.date())
        self.assertEqual(rows[0].status,'finished')
        self.assertFalse(self.board.failures)
        self.assertEqual(self.store.get(PREFIX+'fnk_selection')[0]['id'],'sports:2')

    def test_stalled_live(self):
        self.primary.day.return_value = ([replace(self.fnk,status='live',checked=self.now-310,
             home_score=0,away_score=0)], self.now)
        with patch('sports_scoreboard.parse_match',return_value=self.s):
            rows,_ = self.board.day(self.day.date())
        self.assertEqual(rows[0].home_score,1)

    def test_correction_requires_two_observations_and_espn(self):
        self.primary.day.return_value=([],self.now)
        self.store.set(PREFIX+'seen:1',{'sports:2':dict(status='live',score=[2,0],announced_score=[2,0])})
        with patch('sports_scoreboard.parse_match',return_value=self.s),patch(
                'espn_finals.confirms_correction',return_value=False) as confirm:
            with self.assertRaises(FootballError):self.board.day(self.day.date())
            confirm.assert_not_called()
            self.now+=20
            with self.assertRaises(FootballError):self.board.day(self.day.date())
            confirm.return_value=True
            self.now+=20
            rows,_=self.board.day(self.day.date())
            self.assertEqual(rows[0].home_score,1)

    def test_consistent_saved_final_not_polled_again(self):
        self.primary.day.return_value=([],self.now)
        with patch('sports_scoreboard.parse_match',return_value=replace(self.s,status='finished')):
            self.board.day(self.day.date())
        self.store.set(PREFIX+'seen:1',{'sports:2':dict(status='finished',score=[1,0])})
        rows,_=self.board.day(self.day.date())
        self.assertEqual(rows[0].status,'finished')
        self.fetch.assert_called_once()

    def test_default_and_opt_out(self):
        with patch.dict('os.environ',{},clear=True):
            self.assertIsInstance(Football(self.store).source,SportsScoreboard)
        with patch.dict('os.environ',{'BUBUS_SPORTS_FALLBACK':'0'}):
            self.assertNotIsInstance(Football(self.store).source,SportsScoreboard)

    def test_sports_button_uses_saved_forecast_id(self):
        from sports_identity import bind_forecast_buttons
        from live_football import scoreboard_text
        page = scoreboard_text([self.s],self.day.date(),self.now)
        record = dict(home='Ливерпуль',away='Лидс Юнайтед',competition='Чемпионат Англии',
                      kickoff=self.s.kickoff,match_id='s365:123')
        bind_forecast_buttons(page,[self.s],[record])
        self.assertEqual(page.prediction_buttons['fp:0']['match_id'],'s365:123')
        self.assertEqual(self.s.id,'sports:2')
