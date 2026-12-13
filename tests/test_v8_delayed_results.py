import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import ExitStack

import football_forecast_v8_single as v8
import forecast_service as service


class DelayedResultsTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,2,18,tzinfo=timezone.utc)
        self.row=dict(competition='EPL',date='2026-12-01',
            kickoff_candidate_utc='2026-12-01T20:00:00+00:00',
            schedule_status='TIMED',state_status='STATE_UNAVAILABLE',finished=None,
            home_score=None,away_score=None,result_source=None,result_date=None)
        self.info=dict(status='BLOCKED',quarantined=[],undated=[],unresolved=[self.row])

    def test_complete_day_cutoff_for_recent_delay(self):
        self.assertEqual(v8.training_cutoff(self.info,self.now),date(2026,12,1))

    def test_short_name_and_settled_date_only_gap(self):
        import tempfile,json
        from pathlib import Path
        self.assertEqual(v8.mapped_team({'халл сити':'Hull City'},'Халл'),'Hull City')
        self.assertNotEqual(v8.soccer.identity('Халл'),v8.soccer.identity('Халл Сити'))
        row=dict(self.row,home='Hull City',away='Tottenham Hotspur',
                 schedule_status='DISCOVERED',kickoff_verified=False,kickoff_candidate_utc=None)
        start=datetime(2026,12,1,18,tzinfo=v8.MOSCOW)
        now=start+timedelta(hours=36)
        record=dict(home='Халл',away='Тоттенхэм',competition='Чемпионат Англии',
                    match_id='sports:123',kickoff=start.timestamp())
        final=dict(match_id=record['match_id'],competition=record['competition'],score_90=[0,0],
                   actual=1,forecast_sha256=service.checksum(record),checked=start.timestamp()+7200)
        with tempfile.TemporaryDirectory() as tmp, patch.object(service,'JOURNAL',Path(tmp)), patch.object(
                service,'identity',return_value='key'),patch('forecast_report_selection.select',return_value=[record]),patch.object(
                v8.mapping_module,'load_mapping',return_value={'EPL':{'халл сити':'Hull City','тоттенхэм':'Tottenham Hotspur'}}):
            path=Path(tmp)/'results/key.json'
            path.parent.mkdir()
            self.assertFalse(v8.settled_recent_fixture(row,now))
            path.write_text(json.dumps(final))
            self.assertEqual(v8.training_cutoff(dict(self.info,unresolved=[row]),now),start.date())
            self.assertFalse(v8.settled_recent_fixture(row,start+timedelta(hours=48)))
            self.assertFalse(v8.settled_recent_fixture(dict(row,finished=False),now))
            path.write_text(json.dumps(dict(final,forecast_sha256='wrong')))
            self.assertFalse(v8.settled_recent_fixture(row,now))

    def test_date_only_calendar_uses_same_bounded_complete_day(self):
        row=dict(self.row,schedule_status='DISCOVERED',kickoff_verified=False,kickoff_candidate_utc=None)
        info=dict(self.info,unresolved=[self.row,row])
        self.assertEqual(v8.training_cutoff(info,self.now),date(2026,12,1))
        with self.assertRaises(v8.V8Unavailable):
            v8.training_cutoff(info,datetime(2026,12,2,21,tzinfo=timezone.utc))
        for change in (dict(date=None),dict(finished=True),dict(home_score=1),
                       dict(kickoff_verified=True),dict(kickoff_candidate_utc='2026-12-01T20:00:00+00:00')):
            with self.subTest(change=change),self.assertRaises(v8.V8Unavailable):
                v8.training_cutoff(dict(info,unresolved=[dict(row,**change)]),self.now)

    def test_ready_history_not_shifted(self):
        self.info.update(status='READY_CANDIDATE',unresolved=[])
        self.assertEqual(v8.training_cutoff(self.info,self.now),date(2026,12,2))

    def test_unverified_hour_excludes_entire_yesterday(self):
        row=dict(self.row,competition='LaLiga',schedule_status='TIMED_UNVERIFIED',kickoff_verified=False)
        info=dict(self.info,unresolved=[row])
        self.assertEqual(v8.training_cutoff(info,self.now),date(2026,12,1))
        # 48 hours measured from the beginning of the date, not the guessed hour.
        with self.assertRaises(v8.V8Unavailable):
            v8.training_cutoff(info,datetime(2026,12,2,21,tzinfo=timezone.utc))
        for change in (dict(home_score=1),dict(finished=False),dict(kickoff_verified=True),
                       dict(date=None),dict(kickoff_candidate_utc=None),
                       dict(kickoff_candidate_utc='2026-12-02T20:00:00+00:00'),
                       dict(schedule_status='POSTPONED')):
            with self.subTest(change=change),self.assertRaises(v8.V8Unavailable):
                v8.training_cutoff(dict(info,unresolved=[dict(row,**change)]),self.now)
        self.assertFalse(v8.recent_unverified_day(row,datetime(2026,12,1,22,tzinfo=v8.MOSCOW)))

    def test_delay_limit_not_extended_indefinitely(self):
        for now in (datetime(2026,12,3,20,tzinfo=timezone.utc), self.now+timedelta(days=7)):
            with self.assertRaises(v8.V8Unavailable):v8.training_cutoff(self.info,now)

    def test_conflicts_undated_and_partial_results_still_block(self):
        for field in ('quarantined','undated'):
            with self.subTest(field=field),self.assertRaises(v8.V8Unavailable):
                v8.training_cutoff(dict(self.info,**{field:[self.row]}),self.now)
        for change in (dict(home_score=1),dict(finished=True),dict(result_source='partial'),
                       dict(date='2026-11-30'),dict(kickoff_candidate_utc=None)):
            with self.subTest(change=change),self.assertRaises(v8.V8Unavailable):
                v8.training_cutoff(dict(self.info,unresolved=[dict(self.row,**change)]),self.now)

    def test_all_gaps_must_fit_window(self):
        old=dict(self.row,date='2026-11-29',kickoff_candidate_utc='2026-11-29T20:00:00+00:00')
        with self.assertRaises(v8.V8Unavailable):
            v8.training_cutoff(dict(self.info,unresolved=[self.row,old]),self.now)

    def test_cutoff_applies_to_ratings_form_totals_and_record(self):
        match=SimpleNamespace(id='s365:123',status='scheduled',kickoff=self.now.timestamp()+7200,
            competition='Чемпионат Англии',home='Астон Вилла',away='Эвертон')
        old=SimpleNamespace(day=date(2026,11,30)); newer=SimpleNamespace(day=date(2026,12,1))
        context=dict(combined=[old,newer],bridge={'EPL':{'Villa':{'historical_id':1},'Everton':{'historical_id':2}}},
            upcoming=[(date(2026,12,2),'EPL',dict(home='Villa',away='Everton',match_id='calendar:123'))])
        goals=dict(most_likely_score=[2,1],expected_home=1.5,expected_away=1.0,over={2.5:.5},btts=.5)
        with ExitStack() as stack:
            stack.enter_context(patch.object(v8.mapping_module,'load_mapping',return_value={'EPL':{'астон вилла':'Villa','эвертон':'Everton'}}))
            stack.enter_context(patch.object(v8.readiness,'evaluate',return_value=dict(snapshot_id='snap',leagues={'EPL':self.info})))
            stack.enter_context(patch.object(v8.loader,'load_current_matches',return_value=dict(snapshot_id='snap',matches=[],counts={})))
            stack.enter_context(patch.object(v8.research,'build_context',return_value=context))
            ratings=stack.enter_context(patch.object(v8.engine,'rating_before',return_value={}))
            forecast=stack.enter_context(patch.object(v8.engine,'forecast_at',return_value=({'V3':[.5,.3,.2]},None)))
            totals=stack.enter_context(patch.object(v8.totals,'analyze',return_value=goals))
            stack.enter_context(patch.object(v8,'render_forecast',return_value='Forecast'))
            result=v8.calculate_match(match,now=self.now)
        self.assertEqual(ratings.call_args.args[1],date(2026,12,1))
        self.assertEqual(forecast.call_args.args[1],[old])
        self.assertEqual(totals.call_args.args[2],[old])
        self.assertEqual(result['training_before'],'2026-12-01')
        self.assertEqual(result['data_delay_days'],1)
        self.assertEqual(result['created_utc'],self.now.isoformat())
        self.assertEqual(result['history_count'],1)

    def test_delay_disclosed_without_changing_old_render(self):
        record=dict(method='v8_ensemble',message='Forecast',training_before='2026-12-01',
            schema=service.VERSION,market='90_minutes_1x2',score=[2,1],
            probabilities=[.5,.3,.2],created=1,kickoff=2,production_eligible=False,
            home='Home',away='Away',competition='League',expected_goals={'home':1.5,'away':1},over={},btts=.5)
        self.assertNotIn('задерживает',service.render(record))
        result=service.render(dict(record,data_delay_days=1))
        self.assertIn('<i>',result)
        self.assertIn('2026-12-01',result)
        self.assertIn('задерживает',result)
