import hashlib
import json
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch, Mock

from bot import Store
from goal_videos import GoalVideos, KEY
from live_football import Goal, Match, PREFIX
from album_goal_automatic import discover
from attach_match_album import archived_sports_url
import album_goal_delivery as d


def clip(child, clock, score):
    return dict(post_id=child, sha256=hashlib.sha256(str(child).encode()).hexdigest(),
                observations=[dict(second=s, result=dict(visible=True, home_team='INT', away_team='TOR',
                    home_score=score, away_score=0, clock=f'{clock}:{s:02}')) for s in (2,6)])


class AlbumTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.path = self.root/'bot.sqlite3'
        self.store = Store(self.path)
        GoalVideos(self.store)
        goals = tuple(Goal(str(i),(i,0),f'{i*10}′','Игрок','goal','') for i in [1,2])
        self.match = Match('fnk:123','Чемпионат Италии','Интер','Торино',10000,
                           'finished','',2,0,'url', goals=goals)
        self.store.set('chat_id',1)
        self.store.set(PREFIX+'enabled',True)
        self.store.set(KEY+'catchup_enabled',True)
        self.store.set(PREFIX+'fnk_selection',[asdict(self.match)])
        self.marker = self.root/'album_goals_since'
        self.marker.write_text('9999')
        self.folder = self.root/'123'
        self.folder.mkdir()
        self.report = dict(source='idmanvideo/123', caption='Inter 2:0 Torino', timestamp=17000,
                           clips=[clip(123,19,1),clip(124,9,0)])
        with self.store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS match_album_trials(chat_id,message_id,source,status);
                CREATE TABLE IF NOT EXISTS football_goal_posts(chat_id,message_id,match_id,payload,send_state,edit_state);
                INSERT INTO match_album_trials(chat_id,message_id,source,status) VALUES(1,3,'idmanvideo/123','attached');
                INSERT INTO messages(chat_id,message_id,timestamp,human,text,body)
                VALUES(1,3,16500,0,'final','Интер — Торино · 2:0');
            """)
            for i,g in enumerate(goals,1):
                body = f'Интер — Торино · {i}:0\\n{g.minute} · Гол · {i}:0'
                db.execute('INSERT INTO messages(chat_id,message_id,timestamp,human,text,body) VALUES(1,?,?,0,?,?)',
                           (i,10000+i*600,body,body))
                db.execute("INSERT INTO goal_video_jobs VALUES(1,?,'fnk:123',?,18000,?,'cancelled')",
                           (i,10000+i*600,json.dumps(dict(goal=asdict(g),competition=self.match.competition))))
                db.execute("INSERT INTO goal_video_diagnostics VALUES(1,?,18000,'expired','',0)",(i,))
                db.execute("""INSERT INTO football_goal_posts(chat_id,message_id,match_id,payload,send_state,edit_state)
                              VALUES(1,?,'fnk:123','{}','confirmed','idle')""",(i,))
        self.client = Mock(spec=['edit_video'])
        self.client.edit_video.side_effect = lambda chat,mid,data,text: dict(chat=dict(id=chat),message_id=mid,video=dict(file_id='v'))
        for target, result in [('album_goal_delivery.refresh_match',self.match),
                               ('album_goal_delivery.fetch_public','html'),
                               ('album_goal_delivery.album',(self.report['caption'],17000,[(123,'123'),(124,'124')])),
                               ('attach_goal_video.connected_telegram',self.client),
                               ('attach_goal_video.fetch_html','page'),
                               ('attach_goal_video.parse_broadcast',self.match)]:
            stack.enter_context(patch(target,return_value=result))
        self.download = stack.enter_context(patch('album_goal_delivery.download_album_clip',side_effect=lambda u,s:u.encode()))
        self.compact = stack.enter_context(patch('album_goal_delivery.compact',side_effect=lambda data:data))

    def scan(self):
        (self.folder/'report_enriched.json').write_text(json.dumps(self.report))
        d.process_reports(discover(self.path,19000),self.root,self.path)
        return [(c.args[1],c.args[2]) for c in self.client.edit_video.call_args_list]

    def test_reverse_order_and_restart(self):
        self.assertEqual(self.scan(),[(2,b'123'),(1,b'124')])
        self.assertEqual(self.scan(),[(2,b'123'),(1,b'124')])
        self.assertEqual(self.compact.call_count,2)

    def test_partial(self):
        self.report['clips'][0]['observations'].pop()
        self.assertEqual(self.scan(),[(1,b'124')])

    def test_same_frame_or_frozen_clock(self):
        for c in self.report['clips']:
            c['observations'][0]['second']=6
        self.assertEqual(self.scan(),[])
        self.report['clips']=[clip(123,19,1),clip(124,9,0)]
        for c in self.report['clips']:
            c['observations'][0]['result']['clock']=c['observations'][1]['result']['clock']
        self.assertEqual(self.scan(),[])

    def test_duplicate_target_or_file(self):
        self.report['clips'][0]=clip(123,9,0)
        self.assertEqual(self.scan(),[])
        self.report['clips'][0]=clip(123,19,1)
        self.report['clips'][0]['sha256']=self.report['clips'][1]['sha256']
        self.assertEqual(self.scan(),[])

    def test_disabled_historical_excluded(self):
        self.marker.unlink()
        self.assertEqual(self.scan(),[])
        self.marker.write_text('10001')
        self.assertEqual(self.scan(),[])
        self.marker.write_text('9999')
        (self.root/'album_exclusions.txt').write_text('idmanvideo/123')
        self.assertEqual(self.scan(),[])
        self.download.assert_not_called()

    def test_cancel_during_download(self):
        def cancel(url,source):
            with self.store.db() as db:
                db.execute("""UPDATE football_goal_posts SET payload='{"cancelled":true}'""")
            return url.encode()
        self.download.side_effect=cancel
        self.assertEqual(self.scan(),[])

    def test_uncertain_and_attached(self):
        with self.store.db() as db:
            db.execute("UPDATE goal_video_jobs SET status=CASE message_id WHEN 1 THEN 'uncertain' ELSE 'attached' END")
        self.assertEqual(self.scan(),[])

    def test_digest_change(self):
        self.download.side_effect=lambda *args:b'other'
        self.assertEqual(self.scan(),[])
        self.compact.assert_not_called()


class HistoricalLinkTests(unittest.TestCase):
    def test_return_leg_recovered_only_when_requested(self):
        from attach_match_album import refresh_match
        from attach_goal_video import AttachError
        from dataclasses import replace
        original = Match('sports:123','Серия А Италия','Интер','Торино',10000,
                         'finished','',2,0,'https://www.sports.ru/football/match/321/')
        future = replace(original,id='sports:456',kickoff=50000,status='scheduled',
                         url='https://www.sports.ru/football/match/inter-vs-torino/')
        selection = dict(asdict(original),url=future.url)
        with patch('sports_shadow.fetch_match',side_effect=lambda u:u), \
                patch('sports_source.parse_match',side_effect=lambda u:original if u==original.url else future), \
                patch('attach_match_album.archived_sports_url',return_value=original.url):
            with self.assertRaises(AttachError):
                refresh_match(selection)
            self.assertEqual(refresh_match(selection,allow_archive=True),original)

    def test_require_exact_identity_and_local_numeric_path(self):
        sel = dict(id='sports:123',status='finished',competition='Серия А Италия',kickoff=10000,
                   home='Интер',away='Торино',home_score=2,away_score=0)
        row = dict(id='123',scheduledAt='1970-01-01T02:46:40Z',link='/football/match/321/',
                   tournament=dict(name=sel['competition']),home=dict(name='Интер',score=2),
                   away=dict(name='Торино',score=0))
        def find(*games):
            state = {'football-online-historic-games':dict(versus=dict(list=games))}
            with patch('sports_ssr.extract_match_state',return_value=state):
                return archived_sports_url('html',sel)
        self.assertEqual(find(row),'https://www.sports.ru/football/match/321/')
        self.assertIsNone(find(row,row))
        for change in (dict(id='456'),dict(link='//example.org/football/match/321/'),
                       dict(home=dict(name='Интер',score=1)),dict(away=dict(name='Милан',score=0)),
                       dict(scheduledAt='1970-01-02T02:46:40Z'),dict(tournament=dict(name='Кубок'))):
            self.assertIsNone(find(dict(row,**change)))
