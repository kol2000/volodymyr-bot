import sqlite3
import unittest
from unittest.mock import patch
from datetime import datetime
import espn_finals
import health_monitor
import forecast_cycle
import football_europe_bundesliga_monitor_v2 as calendar
from sports_source import parse_match
from live_football import FootballError
from attach_match_album import confirm_caption


class FootballRepair(unittest.TestCase):
    def test_foreign_premier_leagues_and_notice(self):
        from goal_videos import domestic_broadcast
        for name in ('Премьер-лига Англия (АПЛ)','Премьер-лига Украины'):
            self.assertFalse(domestic_broadcast(name))
        for name in ('Премьер-лига России','Премьер-лига, 15-й тур.','Премьер-лига Россия','РПЛ'):
            self.assertTrue(domestic_broadcast(name))
        check=health_monitor.result('warn','Ковентри. Поиск без совпадений — Ренн')
        check['alert_detail']='Ковентри'
        _,alerts=health_monitor.incident_step({'Видео голов':dict(count=2)},{'Видео голов':check},3000)
        self.assertEqual(alerts,['⚠ Видео голов: Ковентри'])

    def setUp(self):
        self.record = dict(match_id='s365:123', home='Манчестер Юнайтед', away='Ковентри Сити',
                           competition='Чемпионат Англии', kind='european_league', kickoff=1796482800)
        self.event = dict(id='123', date='2026-12-05T16:35Z',
            status={'type':dict(name='STATUS_FULL_TIME',state='post',completed=True)},
            competitions=[dict(competitors=[
                dict(homeAway='away',team=dict(displayName='Coventry City'),score='1'),
                dict(homeAway='home',team=dict(displayName='Manchester United'),score='3')])])
        self.data = dict(leagues=[dict(slug='eng.1')],events=[self.event])

    def lookup(self):
        return espn_finals.final(self.record,lambda *_: self.data)

    def test_exact_sides_and_real_kickoff(self):
        result = self.lookup()
        self.assertEqual((result.home_score,result.away_score,result.kickoff),(3,1,1796488500))

    def test_live_correction_cannot_settle(self):
        from dataclasses import replace
        m=replace(self.lookup(),status='live')
        self.event['status']['type']=dict(name='STATUS_SECOND_HALF',state='in',completed=False)
        with self.assertRaises(FootballError):self.lookup()
        self.assertTrue(espn_finals.confirms_correction(m,lambda *_:self.data))
        for bad in (replace(m,away_score=2),replace(m,kickoff=m.kickoff+60),replace(m,status='finished')):
            self.assertFalse(espn_finals.confirms_correction(bad,lambda *_:self.data))

    def test_nonfinal_duplicate_wrong_date(self):
        for change in (dict(date='2026-12-06T16:35Z'),dict(status={'type':dict(name='LIVE')})):
            self.data['events']=[dict(self.event,**change)]
            with self.assertRaises(FootballError): self.lookup()
        self.data['events']=[self.event,self.event]
        with self.assertRaises(FootballError): self.lookup()

    def test_cascade(self):
        result=self.lookup()
        with patch('forecast_cycle.primary_result',side_effect=FootballError('captcha')), \
             patch('forecast_cycle.reserve_lookup',side_effect=TimeoutError), \
             patch('espn_finals.final',return_value=result):
            self.assertEqual(forecast_cycle.fetch_result(self.record),result)

    def test_prefer_fnk_then_sports_over_soccer(self):
        result=self.lookup()
        self.record['kickoff']=result.kickoff
        with patch('forecast_cycle.primary_result',return_value=result) as primary, patch(
                'forecast_cycle.reserve_lookup',return_value=result) as reserve:
            forecast_cycle.fetch_result(self.record)
            primary.assert_not_called()
            reserve.assert_called_once()
            forecast_cycle.fetch_result(dict(self.record,match_id='fnk:1'))
            primary.assert_called_once()
            reserve.assert_called_once()

    def test_calendar_no_rollback(self):
        self.assertTrue(calendar.approved_transition(calendar.INITIAL_ID,calendar.JAN14_ID))
        self.assertFalse(calendar.approved_transition(calendar.JAN14_ID,calendar.INITIAL_ID))
        self.assertFalse(calendar.approved_transition(calendar.JAN14_ID,'0'*64))

    def test_penalty_and_stoppage(self):
        event=dict(id=14,team='away',homeScore=0,awayScore=1,matchTime=90,stoppageMin=12,
                   goalScorer={'name':'Игрок'},type='SCORE_CHANGE',typeScore='PENALTY')
        state={'football-online-match':dict(id=123,linkToHub='/football/match/a-b/',
               scheduledAt='2026-12-12T13:00:00Z',matchStatus='CLOSED',tournamentName='Ла Лига Испания',
               scores=dict(home=0,away=1)), 'football-online-teams':dict(home=dict(name='A'),away=dict(name='B')),
               'football-online-events':dict(events=[event])}
        with patch('sports_source.extract_match_state',return_value=state):
            goal,=parse_match('').goals
            self.assertEqual((goal.kind,goal.minute),('penalty-goal','90+12′'))
            event['typeScore']='UNKNOWN'
            with self.assertRaises(FootballError): parse_match('')

    def test_album(self):
        confirm_caption('La Liqa Levante 3:3 Deportivo Alaves','Леванте','Алавес',(3,3))

    def test_checked_foreign_search_is_not_a_queue_failure(self):
        import json
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE goal_video_jobs(chat_id,message_id,match_id,status,created,expires,payload);
            CREATE TABLE goal_video_diagnostics(chat_id,message_id,checked,reason,detail,final_checked);
            INSERT INTO goal_video_jobs VALUES(1,1,'A','cancelled',1,7201,NULL),(1,2,'A','pending',900,8100,NULL);
            INSERT INTO goal_video_diagnostics VALUES(1,1,7210,'expired','waiting',7100),
                (1,2,7400,'waiting','score_mismatch',0);
        """)
        def league(name):
            db.execute('UPDATE goal_video_jobs SET payload=?',(json.dumps(dict(
                home='Ницца',away='Ланс',competition=name,kickoff=1)),))
        with patch('health_monitor.db',return_value=db),patch('health_monitor.time.time',return_value=7500):
            league('Лига 1 Франция')
            self.assertEqual(health_monitor.video_jobs()['status'],'ok')
            self.assertIn('Ницца',health_monitor.video_jobs()['detail'])
            db.executescript("""
                CREATE TABLE messages(chat_id,message_id,human,timestamp,body,text);
                CREATE TABLE match_album_checks(chat_id,message_id,error,retry_at);
                INSERT INTO messages VALUES(1,3,0,7000,'Ницца — Ланс · 1:2',NULL);
                INSERT INTO match_album_checks VALUES(1,3,'FootballError',7600);
            """)
            for code,reason in [('FootballError','проверить данные'),('DuplicateClip','повтор ролика'),
                                ('sports_inconsistent_score_timeline','хронологии Sports.ru')]:
                db.execute('UPDATE match_album_checks SET error=?',(code,))
                report=health_monitor.video_jobs()
                self.assertEqual(report['status'],'warn')
                self.assertIn(reason,report['alert_detail'])
            db.execute('DELETE FROM match_album_checks')
            league('Кубок России')
            self.assertEqual(health_monitor.video_jobs()['status'],'warn')
            league('Лига 1 Франция')
            for why in ('download_failed','source_unavailable','identity_unresolved','telegram_failed'):
                db.execute('UPDATE goal_video_diagnostics SET reason=? WHERE message_id=2',(why,))
                self.assertEqual(health_monitor.video_jobs()['status'],'warn')
            db.execute("UPDATE goal_video_diagnostics SET reason='waiting',detail='desktop_pending' WHERE message_id=2")
            self.assertEqual(health_monitor.video_jobs()['status'],'warn')
            db.execute("UPDATE goal_video_diagnostics SET detail='score_mismatch' WHERE message_id=2")
            db.execute('UPDATE goal_video_diagnostics SET final_checked=0')
            self.assertEqual(health_monitor.video_jobs()['status'],'warn')

    def test_healthy_poll_can_hide_missing_videos(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE goal_video_jobs(chat_id,message_id,match_id,status,created,expires);
            CREATE TABLE goal_video_diagnostics(chat_id,message_id,checked,reason);
            INSERT INTO goal_video_jobs VALUES(1,1,'A','pending',1,5000),(1,2,'A','pending',2,5000);
            INSERT INTO goal_video_diagnostics VALUES(1,1,2999,'waiting'),(1,2,2999,'waiting');
        """)
        with patch('health_monitor.db',return_value=db),patch('health_monitor.time.time',return_value=3000):
            self.assertEqual(health_monitor.video_jobs()['status'],'warn')
            db.execute("UPDATE goal_video_jobs SET status='attached'")
            self.assertEqual(health_monitor.video_jobs()['status'],'ok')
