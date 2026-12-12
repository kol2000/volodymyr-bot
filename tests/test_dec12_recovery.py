import unittest
from unittest.mock import patch, Mock
from tempfile import TemporaryDirectory
from pathlib import Path
from datetime import datetime, timedelta
from dataclasses import replace
import json
from live_football import Match, FootballError, MOSCOW
from forecast_notifications import refresh_reports
from forecast_reserve import complete_schedule, reserve_final


class Recovery(unittest.TestCase):
    def setUp(self):
        self.dt = datetime(2026,12,11,22,30,tzinfo=MOSCOW)
        self.r = dict(match_id='s365:123',home='Гамбург',away='Шальке 04',
                      kickoff=self.dt.timestamp(),competition='Чемпионат Германии',
                      kind='european_league',source_url='original')
        self.m = Match('sports:42','Бундеслига Германия','Гамбург','Шальке',
                       self.r['kickoff'],'finished','',1,3,'sports-url')

    def test_exact_final_preserves_provenance(self):
        with patch('forecast_reserve.calendar',return_value=[self.m]), patch(
                'forecast_reserve.fetch_match',return_value='html'), patch(
                'forecast_reserve.parse_match',return_value=self.m):
            final=reserve_final(self.r)
            self.assertEqual((final.id,final.url,final.away),('s365:123','sports-url','Шальке 04'))

    def test_reserve_prematch_and_settlement(self):
        from forecast_reserve import verified_upcoming
        from forecast_cycle import fetch_result
        m=replace(self.m,status='scheduled',source='Sports.ru',home_score=None,away_score=None)
        with patch('forecast_reserve.fetch_match',return_value='html'),patch(
                'forecast_reserve.parse_match',return_value=m) as parse:
            self.assertEqual(verified_upcoming(m,self.dt.date(),0).competition,'Чемпионат Германии')
            for bad in [self.m,replace(m,kickoff=m.kickoff+1),replace(m,url='other'),replace(m,away='Лион')]:
                parse.return_value=bad
                with self.assertRaises(FootballError):verified_upcoming(m,self.dt.date(),0)
            parse.return_value=self.m
            with patch('forecast_reserve.calendar',return_value=[m]),patch(
                    'forecast_cycle.primary_result',side_effect=AssertionError):
                self.assertEqual(fetch_result(dict(self.r,match_id=m.id)).id,m.id)
                with self.assertRaises(FootballError):reserve_final(dict(self.r,match_id='sports:999'))

    def test_conflicts_and_nonfinal(self):
        for rows, page in (([],self.m),([self.m]*2,self.m),([self.m],replace(self.m,status='live')),
                           ([self.m],replace(self.m,kickoff=self.m.kickoff+60)),
                           ([self.m],replace(self.m,away='Бавария'))):
            with patch('forecast_reserve.calendar',return_value=rows), patch(
                    'forecast_reserve.fetch_match',return_value='html'), patch(
                    'forecast_reserve.parse_match',return_value=page):
                with self.assertRaises(FootballError):reserve_final(self.r)

    def test_union_without_duplicates(self):
        other=replace(self.m,home='Бавария',away='Кёльн',id='fnk:1')
        with patch('forecast_reserve.calendar',return_value=[self.m]):
            rows=complete_schedule([other],self.dt.date(),[self.r]*2,self.m.kickoff-1)
            self.assertEqual({m.id for m in rows},{'fnk:1','s365:123'})
            self.assertEqual(complete_schedule([self.m],self.dt.date(),[self.r],0),[self.m])

    def test_no_invented_start_on_outage(self):
        with patch('forecast_reserve.calendar',side_effect=FootballError('offline')):
            self.assertEqual(complete_schedule([],self.dt.date(),[self.r],0)[0].status,'unknown')

    def test_edit_once_only_after_ack(self):
        with TemporaryDirectory() as folder:
            d=Path(folder)/'daily_reports'/'-1'/'2026-12-11'
            d.mkdir(parents=True)
            (d/'attempt.json').write_text(json.dumps(dict(text='Результатов подтверждено: <b>0</b>')))
            edit=Mock(return_value=dict(message_id=5,chat=dict(id=-1)))
            now=self.dt+timedelta(days=1)
            with patch('forecast_notifications.summarize',return_value={'rpl':dict(total=1,settled=1,correct=1,exact=0)}):
                refresh_reports(folder,-1,edit,now)
                edit.assert_not_called()
                (d/'sent.json').write_text('{"message_id":5}')
                refresh_reports(folder,-1,edit,now)
                refresh_reports(folder,-1,edit,now)
                edit.assert_called_once()
                self.assertEqual(edit.call_args.args[:2],(-1,5))
