import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import Mock, patch
from attach_goal_video import AttachError
from attach_match_album import album_history, confirm_caption, run_scan, Document
from goal_videos import VideoError
from replay_goal_videos import channel_history
from test_goal_videos import post
from test_kulichki_football import DAY, START
from test_match_album import page


class VideoScanTests(unittest.TestCase):
    def test_skip_empty_scan_and_share_failed_refresh_per_match(self):
        import recover_goal_videos as recovery
        from goal_videos import Clip
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.db'
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                    CREATE TABLE settings(key PRIMARY KEY,value);
                    CREATE TABLE goal_video_jobs(chat_id,message_id,match_id,created,expires,payload,status);
                    CREATE TABLE goal_video_diagnostics(chat_id,message_id,reason);
                    CREATE TABLE messages(chat_id,message_id,human,timestamp,body,text);
                    CREATE TABLE goal_video_used(chat_id,post);
                """)
                sel = dict(id='x', kickoff=START, competition='Чемпионат Италии')
                settings = {'chat_id':1, recovery.PREFIX+'enabled':True,
                            recovery.KEY+'catchup_enabled':True, recovery.PREFIX+'fnk_selection':[sel]}
                db.executemany('INSERT INTO settings VALUES (?,?)', [(k,json.dumps(v)) for k,v in settings.items()])
                for mid in (1,2):
                    db.execute("INSERT INTO goal_video_jobs VALUES(1,?,'x',?,0,'{}','cancelled')",(mid,START))
                    db.execute("INSERT INTO goal_video_diagnostics VALUES(1,?,'expired')",(mid,))
                    db.execute("INSERT INTO messages VALUES(1,?,0,?,'card','')",(mid,START))
                db.commit()
            with patch.object(recovery,'desktop_ready',return_value=False), \
                    patch.object(recovery,'channel_history',return_value=[]) as history, \
                    patch.object(recovery,'refresh_match',side_effect=OSError) as refresh:
                recovery.automatic(path,now=START+9000)
                refresh.assert_not_called()
                history.return_value = [Clip('idmanvideo',20,START,'test','')]
                recovery.automatic(path,now=START+9600)
                refresh.assert_called_once()

    def test_caption(self):
        caption = 'İtaliya A seriyası "Frozinnone" 2 : 6 "Lastio"'
        confirm_caption(caption, 'Фрозиноне', 'Лацио', (2, 6))
        for home, away, score in [('Фрозиноне', 'Лацио', (2, 5)),
                                  ('Лацио', 'Фрозиноне', (2, 6)),
                                  ('Фрозиноне', 'Интер', (2, 6))]:
            with self.assertRaises(AttachError):
                confirm_caption(caption, home, away, score)

    def test_index_preserves_ambiguity(self):
        html = page() * 2 + page().replace('7337', '7350')
        with patch('attach_match_album.Document', wraps=Document) as parser:
            rows = album_history(lambda url: html, pages=1)
            self.assertEqual(parser.call_count, 2)
            self.assertEqual([r['source'] for r in rows], ['idmanvideo/7350'])

    def test_cache_scoped_and_expires(self):
        fetch = Mock(return_value=page())
        def scan(fetch):
            album_history(fetch, pages=1)
        for seconds, calls in [(10, 2), (90, 4)]:
            fetch.reset_mock()
            run_scan(scan, scan, fetch, Mock(side_effect=[0, seconds]))
            self.assertEqual(fetch.call_count, calls)

    def test_failed_fetch_not_cached(self):
        fetch = Mock(side_effect=[VideoError(), 'ok'])
        def first(fetch):
            with self.assertRaises(VideoError):
                fetch('url')
        run_scan(first, lambda fetch: self.assertEqual(fetch('url'), 'ok'), fetch)

    def test_keep_newer_clips_on_older_page_failure_only_in_catchup(self):
        partial = Mock()
        good = post(number=20, stamp=START + 3000)
        read = Mock(side_effect=[good, VideoError(), good, VideoError(), VideoError()])
        clips = channel_history('matchpremier', DAY, 4, read, on_partial=partial)
        self.assertEqual([c.post_id for c in clips], [20])
        partial.assert_called_once_with('matchpremier', 'VideoError')
        with self.assertRaises(VideoError):
            channel_history('matchpremier', DAY, 4, read)
        with self.assertRaises(VideoError):
            channel_history('matchpremier', DAY, 4, read, on_partial=partial)
