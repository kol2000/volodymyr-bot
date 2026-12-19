import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import desktop_reader as reader
from attach_match_album import confirm_caption, AttachError
from bundesliga_dates import verify
from espn_finals import confirms_schedule
from football_forecast_v8_single import confirmed_shift
from goal_videos import VideoError


class Stability(unittest.TestCase):
    def test_expired_is_not_the_same_as_a_revoked_goal(self):
        import sqlite3
        from recover_goal_videos import active_card_filter
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE football_goal_posts(chat_id,message_id,match_id,payload);
            CREATE TABLE jobs(chat_id,message_id,match_id);
            INSERT INTO jobs VALUES(1,2,'a'),(1,3,'a'),(2,2,'a');
            INSERT INTO football_goal_posts VALUES(1,2,'a','{"cancelled":true}'),(1,3,'a','{}');
        """)
        self.assertEqual(db.execute('SELECT count(*) FROM jobs j WHERE 1'+active_card_filter(db)).fetchone(),(2,))

    def test_round(self):
        rows=[dict(home=str(i),away='x',date='2027-01-30',gameweek=i//9+1,
                   kickoff_utc=None,schedule_status='TIME_UNCONFIRMED') for i in range(306)]
        changed=[dict(rows[0],date='2027-01-31'),*rows[1:]]
        check=lambda fetch:verify(dict(matches=rows),dict(matches=changed),date(2026,12,19),fetch)
        with self.assertRaises(ValueError):
            check(lambda n:[])
        evidence=lambda n:[[f"{r['home']} - x",r['date']] for r in changed[:9]]
        self.assertEqual(check(evidence)['1'],evidence(1))
        changed[0]['home']='different'
        with self.assertRaises(ValueError):
            check(evidence)

    def test_shift(self):
        m=SimpleNamespace(id='sports:123',home='Ноттингем Форест',away='Эвертон',
                          competition='Чемпионат Англии',kickoff=1797775200)
        sides=[dict(homeAway=k,team=dict(displayName=v)) for k,v in
               [('home','Nottingham Forest'),('away','Everton')]]
        event=dict(id='123',date='2026-12-20T14:00Z',competitions=[dict(competitors=sides)],
                   status=dict(type=dict(name='STATUS_SCHEDULED',state='pre',completed=False)))
        fetch=lambda slug,day:dict(leagues=[dict(slug=slug)],events=[event])
        self.assertTrue(confirms_schedule(m,fetch))
        event['date']='2026-12-20T14:01Z'
        self.assertFalse(confirms_schedule(m,fetch))
        row=dict(home='a',away='b',competition='EPL',state_status='STATE_UNAVAILABLE',
                 schedule_status='DISCOVERED',kickoff_verified=False,date='2026-12-19')
        check=lambda rows:confirmed_shift(m,rows,'EPL','a','b',date(2026,12,20))
        with patch('espn_finals.confirms_schedule',return_value=True):
            self.assertEqual(check([row]),[row])
            self.assertEqual(check([row,row]),[])
            self.assertEqual(check([dict(row,finished=True)]),[])
            self.assertEqual(check([dict(row,date='2026-12-10')]),[])

    def test_album(self):
        text='Bundesliqa Bayer Leverkusen 4:1 Ayntraxt Frankfurt'
        confirm_caption(text,'Байер','Айнтрахт Ф',(4,1))
        with self.assertRaises(AttachError):
            confirm_caption(text,'Байер','Айнтрахт Ф',(1,4))

    def test_retry(self):
        with tempfile.TemporaryDirectory() as root, patch.object(reader,'ready',return_value=True):
            output=Path(root)/'out'
            output.mkdir()
            clip=SimpleNamespace(channel='idmanvideo',post_id=12,text='test')
            job=Path(root)/'idmanvideo-12.json'
            status=output/'idmanvideo-12.status.json'
            with patch.multiple(reader,REQUESTS=Path(root),OUTPUT=output):
                for n in range(3):
                    job.write_text(json.dumps(dict(source='idmanvideo/12',caption='test',retry=n)))
                    os.utime(job,(1,1))
                    for reason in ('post_link_mismatch','caption_not_visible'):
                        status.write_text(json.dumps(dict(result=reason,stage='find_caption')))
                        os.utime(status,(2,2))
                        retry=n<2 and reason=='caption_not_visible'
                        with self.assertRaisesRegex(VideoError,'desktop_pending' if retry else 'desktop_check_required'):
                            reader.download(clip)
                        self.assertEqual(json.loads(job.read_text())['retry'],n+int(retry))
