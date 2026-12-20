import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from bot import Store
from football_posts import FootballPosts
from goal_videos import (EPL, KEY, GoalVideos, PublicClips, matches_goal, parse_channel, page_url)
from live_football import PREFIX
from test_live_football import START, fixture, goal
from test_goal_videos import post

TEXT = "🚨 ⚽️ Dan Ndoye scores art 42' 🏴 Nottingham Forest 1-0 Everton 💧 Sponsor #1"
NOW = START+2520
JOKE = '@frankyvidadim евертон ебут'


def parsed(text=TEXT):
    return parse_channel(post(EPL,2394,text,stamp=NOW),EPL)[0]


class EnglishClips(unittest.TestCase):
    def setUp(self):
        self.job = dict(home='Ноттингем Форест',away='Эвертон',created=NOW-90,kickoff=START,
                        competition='Премьер-лига Англия (АПЛ)',goal=dict(score=[1,0],minute='42′'))

    def test_exact(self):
        c = parsed()
        self.assertTrue(matches_goal(c,self.job,NOW))
        self.assertNotIn('Sponsor',c.text)
        self.assertTrue(page_url('https://t.me/s/'+EPL+'?before=2395'))
        self.assertFalse(page_url('https://t.me/s/'+EPL+'_fake'))
        self.assertTrue(matches_goal(parsed('🚨 GOAL Liverpool [3-0] Bournemouth'),
            dict(self.job,home='Ливерпуль',away='Борнмут',competition='Кубок английской лиги, 1/4 финала.',
                 goal=dict(score=[3,0],minute='40′')),NOW))

    def test_reject(self):
        for text in (TEXT.replace('1-0','1-1'),TEXT.replace('42','23'),TEXT.replace('Everton','Liverpool'),
                     TEXT.replace('Nottingham Forest','Everton').replace('1-0 Everton','1-0 Nottingham Forest'),
                     '🚨 red card Nottingham Forest 1-0 Everton','🚨 GOAL DISALLOWED Nottingham Forest 1-0 Everton',
                     '⚽ Nottingham Forest 1-0 Everton 2-0','Nottingham Forest 1-0 Everton'):
            self.assertFalse(matches_goal(parsed(text),self.job,NOW),text)
        for job in (dict(self.job,competition='РПЛ'),dict(self.job,created=NOW-1900)):
            self.assertFalse(matches_goal(parsed(),job,NOW))

    def test_scoped_feed(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            return post(url.split('/')[-1],2394,TEXT,stamp=NOW)
        source=PublicClips(fetch=fetch,clock=lambda:NOW)
        source.recent()
        self.assertEqual(len(calls),2)
        source.include_english(True)
        self.assertEqual(len(source.recent()),3)
        source.recent()
        self.assertEqual(len(calls),5)
        source.include_english(False)
        self.assertFalse(any(c.channel==EPL for c in source.recent()))


class EvertonTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/'test.sqlite')
        self.store.set('chat_id',-100)
        self.store.set(PREFIX+'enabled',True)
        self.source=Mock(errors={},unavailable=[])
        self.source.idman_updates.side_effect=lambda clips: clips
        self.source.recent.return_value=[parsed()]
        self.videos=GoalVideos(self.store,self.source,download=lambda u:b'video',clock=lambda:NOW)
        self.posts=FootballPosts(self.store,self.videos,Mock(),clock=lambda:NOW)
        self.match=dataclasses.replace(fixture('live',(1,0),goals=(goal(minute='42′'),)),
            home='Ноттингем Форест',away='Эвертон',competition='Чемпионат Англии, 16-й тур.')
        self.sent=[]
        self.allowed=lambda chat:True

    def send(self,chat,text):
        self.sent.append(text)
        return dict(chat=dict(id=chat),message_id=len(self.sent))

    def test_live_and_video(self):
        self.posts.observe(-100,fixture('live',(0,0)).state(),self.match,NOW,self.send,self.allowed)
        self.assertEqual(self.sent[1:], [JOKE])
        self.assertNotIn('Sponsor',self.sent[0])
        edit=Mock(return_value=dict(chat=dict(id=-100),message_id=1,video=dict(file_id='confirmed')))
        with patch('goal_video_media.compact',side_effect=lambda b:b):
            self.videos.poll(edit,self.allowed)
        edit.assert_called_once()
        self.assertEqual(edit.call_args.args[:2],(-100,1))
        self.assertNotIn('Sponsor',str(edit.call_args.args[-1]))

    def test_old_job_excluded_even_after_restart(self):
        self.videos.enqueue(-100,self.match,self.match.goals,8,'old',created=NOW-60)
        self.store.set(PREFIX+'seen:-100',{self.match.id:self.match.state()})
        worker=GoalVideos(self.store,self.source,download=Mock(),clock=lambda:NOW+30)
        edit=Mock()
        worker.poll(edit,self.allowed)
        edit.assert_not_called()
        worker.download.assert_not_called()
        self.assertEqual(self.store.get(KEY+'english_since'),NOW)

    def test_once_per_goal_both_sides(self):
        for source in ('fnk:123','sports:456'):
            self.posts.everton_reaction(-100,dataclasses.replace(self.match,id=source),[0,0],[1,0],self.send,self.allowed)
        self.posts.everton_reaction(-100,self.match,[1,0],[2,0],self.send,self.allowed)
        home=dataclasses.replace(self.match,home='Эвертон',away='Фулхэм',kickoff=START+86400)
        self.posts.everton_reaction(-100,home,[1,1],[1,2],self.send,self.allowed)
        self.assertEqual(self.sent,[JOKE]*3)

    def test_no_false_pings(self):
        for before, after in (([0,1],[1,1]),([0,2],[1,2]),([2,0],[2,1]),([2,0],[2,0])):
            self.posts.everton_reaction(-100,self.match,before,after,self.send,self.allowed)
        for change in (dict(status='finished'),dict(status='penalties'),dict(away='Лидс'),dict(verified_correction=True)):
            self.posts.everton_reaction(-100,dataclasses.replace(self.match,**change),[0,0],[1,0],self.send,self.allowed)
        self.assertEqual(self.sent,[])
        send=Mock(return_value=None)
        self.posts.observe(-100,fixture('live',(0,0)).state(),self.match,NOW,send,self.allowed)
        send.assert_called_once()
