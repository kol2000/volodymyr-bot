import unittest
import copy
import json
import sqlite3
import tempfile
import subprocess
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace

from attach_match_album import album, confirm_caption, candidates, automatic, ensure_journal, join_videos, render_and_attach
from attach_goal_video import AttachError
from common import APIError


def page(caption='PSJ 2 : 0 Lion', second_caption=None):
    body = f'<div class="tgme_widget_message_text">{caption}</div>'
    body += f'<div class="tgme_widget_message_text">{second_caption or caption}</div>'
    for number in (7337, 7338):
        body += (f'<a class="grouped_media_wrap" href="https://t.me/idmanvideo/{number}?single">'
                 f'<video src="https://cdn1.telesco.pe/file/{number}.mp4"></video></a>')
    return ('<div class="tgme_widget_message" data-post="idmanvideo/7337">' + body +
            '<time datetime="2026-10-26T21:18:12+00:00"></time></div>')


class MatchAlbumTests(unittest.TestCase):
    def test_paris_fc_weekend_album_not_psg(self):
        confirm_caption('Fransa Liqası Paris 3:1 Monako','Париж','Монако',(3,1))
        with self.assertRaises(AttachError):
            confirm_caption('Paris Saint-Germain 3:1 Monako','Париж','Монако',(3,1))
        with self.assertRaises(AttachError):
            confirm_caption('Paris 3:1 Monako','ПСЖ','Монако',(3,1))

    def test_identical_mobile_caption_and_order(self):
        text, stamp, items = album(page(), 'idmanvideo/7337')
        self.assertEqual([i[0] for i in items], [7337,7338])
        self.assertEqual(text, 'PSJ 2 : 0 Lion')
        self.assertGreater(stamp, 0)

    def test_different_caption_rejected(self):
        with self.assertRaises(AttachError):
            album(page(second_caption='PSJ 3:0 Lion'), 'idmanvideo/7337')

    def test_external_media_rejected(self):
        with self.assertRaises(AttachError):
            album(page().replace('cdn1.telesco.pe','example.com'), 'idmanvideo/7337')

    def test_duplicate_child_rejected(self):
        with self.assertRaises(AttachError):
            album(page().replace('7338','7337'), 'idmanvideo/7337')

    def test_missing_time_zone_rejected(self):
        with self.assertRaises(AttachError):
            album(page().replace('+00:00',''), 'idmanvideo/7337')

    def test_actual_caption(self):
        confirm_caption('Fransa liqa 1 PSJ 2 : 0 "Lion" @idmanvideo', 'ПСЖ', 'Лион', (2,0))

    def test_wrong_team_or_score_rejected(self):
        for caption in ('PSJ 2:0 Lille', 'PSJ 1:0 Lion', 'PSJ 1:0 Lion 2:0', 'PSJ Lion'):
            with self.subTest(caption=caption), self.assertRaises(AttachError):
                confirm_caption(caption, 'ПСЖ', 'Лион', (2,0))


class HistoricalAlbumTests(unittest.TestCase):
    def setUp(self):
        self.history = json.loads((Path(__file__).parent/'fixtures/psg_album_20261027.json').read_text(encoding='utf-8'))
        text, stamp, items = album(self.history['html'], 'idmanvideo/7337')
        self.entry = dict(source='idmanvideo/7337', text=text, stamp=stamp, children=[i[0] for i in items])
        self.now = self.history['posts'][0][1]+60

    def find(self, entries=None, posts=None, selected=None, now=None):
        return candidates(selected if selected is not None else self.history['selected'],
                          posts if posts is not None else self.history['posts'],
                          entries if entries is not None else [self.entry], self.now if now is None else now)

    def test_real_album_only_final_card_across_midnight(self):
        posts = self.history['posts'] + [[1199456,self.now-300,'⚽ Счет изменился\nПСЖ — Лион · 2:0']]
        found = self.find(posts=posts)
        self.assertEqual(found, [dict(date='2026-10-26', message_id=1199457, source='idmanvideo/7337', apply=True)])
        self.assertEqual(self.entry['children'], [7337,7338])

    def test_wrong_score_teams_order_archival_and_time(self):
        for changes in [dict(text='PSJ 1:0 Lion'), dict(text='PSJ 2:0 Lille'), dict(text='Lion 2:0 PSJ'),
                        dict(text='PSJ 2:0 Lion архив'), dict(stamp=self.entry['stamp']-86400),
                        dict(stamp=self.now+3600)]:
            with self.subTest(changes=changes):
                self.assertEqual(self.find(entries=[dict(self.entry,**changes)]), [])

    def test_expired_or_ambiguous_final_card(self):
        self.assertEqual(len(self.find(now=self.now+7*3600)),1)
        self.assertEqual(self.find(now=self.now+8*86400), [])
        duplicate = copy.deepcopy(self.history['posts'][0]); duplicate[0] += 1
        self.assertEqual(self.find(posts=self.history['posts']+[duplicate]), [])

    def test_two_plausible_albums_are_not_guessed(self):
        self.assertEqual(self.find(entries=[self.entry,dict(self.entry,source='idmanvideo/7339')]), [])

    def test_live_or_excluded_match_rejected(self):
        for changes in [dict(status='live'),dict(competition='Первая лига, 15-й тур')]:
            self.assertEqual(self.find(selected=[dict(self.history['selected'][0],**changes)]), [])

    def database(self, path):
        db = sqlite3.connect(path)
        db.executescript('CREATE TABLE settings (key TEXT PRIMARY KEY,value TEXT); CREATE TABLE messages (chat_id INTEGER,message_id INTEGER,timestamp REAL,text TEXT,body TEXT,human INTEGER);')
        values = {'chat_id':123,'livefootball:enabled':True,'livefootball:videos:enabled':True,
                  'livefootball:fnk_selection':self.history['selected']}
        db.executemany('INSERT INTO settings VALUES (?,?)', [(k,json.dumps(v)) for k,v in values.items()])
        for mid,stamp,body in self.history['posts']:
            db.execute('INSERT INTO messages VALUES (?,?,?,?,?,0)', (123,mid,stamp,body,body))
        ensure_journal(db)
        db.commit()
        return db

    def test_restart_does_not_repeat_attached_editing_or_uncertain(self):
        for status in ('attached','editing','uncertain','failed'):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                path = Path(directory)/'bot.sqlite3'
                db = self.database(path)
                db.execute('INSERT INTO match_album_trials VALUES (?,?,?,?,?)',(123,1199457,'idmanvideo/7337','digest',status))
                db.commit(); db.close()
                execute = Mock()
                automatic(path,fetch=lambda _:self.history['html'],execute=execute,now=self.now)
                execute.assert_not_called()

    def test_duplicate_clip_slows_retries(self):
        from attach_match_album import DuplicateClip
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'bot.sqlite3'; self.database(path).close()
            execute=Mock(side_effect=DuplicateClip('duplicate'))
            for now in (self.now,self.now+301):
                automatic(path,fetch=lambda _:self.history['html'],execute=execute,now=now)
            execute.assert_called_once()
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT error FROM match_album_checks').fetchone()[0],'DuplicateClip')

    def test_preparation_failure_backoff(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'bot.sqlite3'; self.database(path).close()
            execute = Mock(side_effect=AttachError('test'))
            for now in (self.now,self.now+60,self.now+301):
                automatic(path,fetch=lambda _:self.history['html'],execute=execute,now=now)
            self.assertEqual(execute.call_count,2)

    def test_disabled_video_does_not_fetch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'bot.sqlite3'; db=self.database(path)
            db.execute('UPDATE settings SET value=? WHERE key=?', ('false','livefootball:videos:enabled'))
            db.commit(); db.close()
            fetch=Mock()
            automatic(path,fetch=fetch,now=self.now)
            fetch.assert_not_called()


class JoinIntegrationTests(unittest.TestCase):
    def test_album_only_requires_exact_independent_final(self):
        from attach_match_album import album_final
        from live_football import FootballError
        row=dict(id='sports:123',status='finished',kickoff=100,home_score=0,away_score=6)
        with patch('attach_match_album.refresh_match',side_effect=FootballError('sports_inconsistent_score_timeline')),patch('espn_finals.final') as final:
            final.return_value=SimpleNamespace(**row)
            self.assertEqual(album_final(row).away_score,6)
            for change in (dict(kickoff=101),dict(away_score=5),dict(status='live')):
                final.return_value=SimpleNamespace(**dict(row,**change))
                with self.assertRaises(AttachError):album_final(row)
            with self.assertRaises(FootballError):album_final(dict(row,status='live'))

    def test_partial_album_requires_manual_count(self):
        with tempfile.TemporaryDirectory() as tmp, patch('attach_match_album.download_album_clip',side_effect=lambda url,src:url.encode()),patch('attach_match_album.join_videos') as join:
            args=SimpleNamespace(source='idmanvideo/123',apply=False)
            def render():
                render_and_attach(args,None,{},(0,3),[(123,'x'),(124,'x'),(125,'y')],'final',Path(tmp),'ffmpeg')
            with self.assertRaises(AttachError):render()
            args.unique_clips=3
            with self.assertRaises(AttachError):render()
            def fake_join(paths,output,ffmpeg):
                self.assertEqual([p.read_bytes() for p in paths],[b'x',b'y'])
                output.write_bytes(b'joined')
                return [1,1],2
            args.unique_clips=2
            join.side_effect=fake_join
            render()
            join.assert_called_once()

    def test_different_sizes_missing_audio_order_and_duration(self):
        try:
            import imageio_ffmpeg
        except ImportError:
            self.skipTest('Run with the video environment to test FFmpeg')
        ff = imageio_ffmpeg.get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first,second = root/'red.mp4',root/'blue.mp4'
            for output,color,size,audio in [(first,'red','320x240',True),(second,'blue','640x360',False)]:
                cmd=[ff,'-y','-v','error','-f','lavfi','-i',f'color=c={color}:s={size}:r=25']
                if audio: cmd += ['-f','lavfi','-i','sine=frequency=440:sample_rate=48000']
                cmd += ['-t','1','-c:v','libx264','-pix_fmt','yuv420p',str(output)]
                subprocess.run(cmd,check=True,capture_output=True,timeout=30)
            joined=root/'joined.mp4'
            durations,total=join_videos([first,second],joined,ff)
            self.assertAlmostEqual(total,2,delta=.2)
            for at,channel in [(.5,0),(1.5,2)]:
                rgb=subprocess.run([ff,'-v','error','-ss',str(at),'-i',str(joined),'-frames:v','1','-vf','scale=1:1','-pix_fmt','rgb24','-f','rawvideo','-'],
                                   check=True,capture_output=True,timeout=15).stdout
                self.assertGreater(rgb[channel],200)
                self.assertLess(rgb[2 if channel==0 else 0],30)


class DeliveryTests(HistoricalAlbumTests):
    def test_success_and_restart_no_second_download(self):
        self.delivery('success')

    def test_uncertain_upload_never_retried(self):
        self.delivery('timeout')

    def test_telegram_retry_after_blocks_other_workers(self):
        self.delivery('rate_limit')

    def test_disable_during_download_prevents_edit(self):
        self.delivery('disabled')

    def test_score_changed_during_download_prevents_edit(self):
        self.delivery('score_changed')

    def delivery(self, scenario):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); path=root/'bot.sqlite3'; db=self.database(path)
            db.execute('CREATE TABLE goal_video_jobs (chat_id INTEGER,message_id INTEGER,status TEXT)')
            db.commit(); db.close()
            original=self.history['posts'][0][2]
            args=SimpleNamespace(source='idmanvideo/7337',message_id=1199457,apply=True)
            match=SimpleNamespace(status='finished',home_score=2,away_score=0)
            telegram=Mock()
            telegram.edit_video.return_value=dict(message_id=1199457,chat=dict(id=123),video=dict(file_id='test'))
            if scenario=='timeout': telegram.edit_video.side_effect=TimeoutError()
            if scenario=='rate_limit': telegram.edit_video.side_effect=APIError('HTTP 429',429,30)
            def join(paths,output,ffmpeg):
                output.write_bytes(b'0000ftypisom'+b'test'*10)
                if scenario=='disabled':
                    with sqlite3.connect(path) as conn:
                        conn.execute('UPDATE settings SET value=? WHERE key=?', ('false','livefootball:videos:enabled'))
                return [1,1],2
            with patch('attach_match_album.STATE',root), patch('attach_match_album.fetch_public',side_effect=[b'first',b'second']) as download, \
                 patch('attach_match_album.join_videos',side_effect=join), patch('attach_match_album.fetch_html',return_value=''), \
                 patch('attach_match_album.parse_broadcast',return_value=match if scenario!='score_changed' else SimpleNamespace(status='finished',home_score=3,away_score=0)), \
                 patch('attach_match_album.connected_telegram',return_value=telegram):
                call=lambda:render_and_attach(args,match,dict(url='https://example.invalid'),(2,0),[(7337,'one'),(7338,'two')],original,root,'ffmpeg')
                if scenario=='success': call()
                else:
                    with self.assertRaises(AttachError): call()
                if scenario in ('success','timeout','rate_limit'):
                    with self.assertRaises(AttachError): call()
                    self.assertEqual(download.call_count,2)
                    self.assertEqual(telegram.edit_video.call_count,1)
                    with sqlite3.connect(path) as conn:
                        state=conn.execute('SELECT status FROM match_album_trials').fetchone()[0]
                    self.assertEqual(state,'attached' if scenario=='success' else 'uncertain')
                    if scenario=='rate_limit':
                        with sqlite3.connect(path) as conn:
                            self.assertGreater(float(conn.execute("SELECT value FROM settings WHERE key='blocked_until'").fetchone()[0]),0)
                else:
                    telegram.edit_video.assert_not_called()


class WorkerTests(unittest.TestCase):
    def test_disabled_or_blocked_worker_starts_no_process(self):
        from match_album_worker import poll
        for setting in ({}, {'chat_id':1}, {'chat_id':1,'livefootball:enabled':True,'livefootball:videos:enabled':False},
                        {'chat_id':1,'livefootball:enabled':True,'blocked_until':99999999999}):
            with patch('match_album_worker.subprocess.Popen') as process:
                poll(SimpleNamespace(get=setting.get),lambda _:True)
                process.assert_not_called()


if __name__ == '__main__':
    unittest.main()
