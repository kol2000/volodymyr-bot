import dataclasses
import unittest
from datetime import datetime,timedelta
from live_football import FootballError,MOSCOW,PREFIX
import test_football_posts as imported_fixture
from test_live_football import goal


class MidnightTests(unittest.TestCase):
    setUp=imported_fixture.PostTests.setUp
    send=imported_fixture.PostTests.send
    edit=imported_fixture.PostTests.edit
    rows=imported_fixture.PostTests.rows
    video_row=imported_fixture.PostTests.video_row

    def setup_midnight(self,failed_day):
        self.now[0]=datetime(2026,11,4,0,10,tzinfo=MOSCOW).timestamp()
        kickoff=datetime(2026,11,3,23,0,tzinfo=MOSCOW).timestamp()
        self.match=dataclasses.replace(self.match,kickoff=kickoff)
        self.store.set(PREFIX+'seen:-100',{self.match.id:self.match.state()})
        self.match=dataclasses.replace(self.match,home_score=1,away_score=0,goals=(goal((1,0),'65′'),))
        self.calls=[]
        def day(d):
            self.calls.append(d)
            if d==failed_day:raise FootballError('soccer365_wrong_teams')
            return [self.match],self.now[0]
        self.source.day=day
        self.source.name='Футбол на Куличках + Soccer365'

    def test_today_failure_keeps_yesterday_goal_and_video_queue(self):
        today=datetime(2026,11,4).date()
        self.setup_midnight(today)
        self.football.poll(self.send,lambda c:True,staged=self.posts)
        self.assertEqual(self.calls,[today-timedelta(days=1),today])
        self.assertEqual(len(self.telegram.sent),1)
        self.assertIsNotNone(self.video_row())
        self.assertIn('2026-11-04',self.store.get(PREFIX+'error'))
        self.now[0]+=30
        self.football.poll(self.send,lambda c:True,staged=self.posts)
        self.assertEqual(len(self.telegram.sent),1)

    def test_yesterday_failure_does_not_block_today(self):
        self.setup_midnight(datetime(2026,11,3).date())
        self.football.poll(self.send,lambda c:True,staged=self.posts)
        self.assertEqual(len(self.telegram.sent),1)

    def test_all_dates_fail_no_post_or_seen_advance(self):
        self.setup_midnight(None)
        original=self.store.get(PREFIX+'seen:-100')
        def unavailable(d):raise FootballError('offline')
        self.source.day=unavailable
        self.football.poll(self.send,lambda c:True,staged=self.posts)
        self.assertEqual(self.telegram.sent,[])
        self.assertEqual(self.store.get(PREFIX+'seen:-100'),original)
        self.assertEqual(self.store.get(PREFIX+'next_poll'),self.now[0]+30)


if __name__=='__main__':unittest.main()
