import copy
import json
import unittest
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,matches_goal,temporal_matches
import test_goal_videos as fixtures


class TimingTests(unittest.TestCase):
    def setUp(self):
        data=json.loads((Path(__file__).parent/'fixtures/matchpremier_cup_20261027.json').read_text(encoding='utf-8'))
        self.jobs=sorted(data['jobs'],key=lambda j:sum(j['goal']['score']))
        self.job=self.jobs[0]
        self.clip=Clip('matchpremier',900,self.job['created']+90,'Какая пушка!','https://cdn1.telesco.pe/file/test.mp4')
        self.now=self.clip.timestamp+60

    def check(self,clip=None,peers=None,clips=None,active=(),now=None):
        clip=clip or self.clip
        return temporal_matches(clip,self.job,peers if peers is not None else self.jobs,
                                clips if clips is not None else [clip],now or self.now,active)

    def test_time_and_short_caption_can_recover_unknown_identity(self):
        self.assertFalse(matches_goal(self.clip,self.job,self.now))
        self.assertTrue(self.check())

    def test_old_early_or_unsettled_publication_rejected(self):
        for delta in (-1,301):
            clip=replace(self.clip,timestamp=self.job['created']+delta)
            self.assertFalse(self.check(clip=clip,now=clip.timestamp+60))
        self.assertFalse(self.check(now=self.clip.timestamp+44))

    def test_other_goals_and_two_videos_are_ambiguous(self):
        other=copy.deepcopy(self.job);other['created']+=20;other['goal']['score']=[2,0]
        self.assertFalse(self.check(peers=[self.job,other]))
        self.assertFalse(self.check(clips=[self.clip,replace(self.clip,post_id=901)]))
        # A second clip published just now also blocks assignment after download.
        self.assertFalse(self.check(clips=[self.clip,replace(self.clip,post_id=901,timestamp=self.now-1)]))

    def test_interviews_replays_negatives_wrong_score_and_minute(self):
        for text in ['Вот это было красиво','Интервью: какой гол','Повтор: какая пушка!',
                     'Пушка в штангу','Не забил гол','Гол отменен','Забил бы гол',
                     'Тренировка: гол','Гол года! Вспоминаем','Гол! 3:0','Гол на 80′',
                     'Третий гол Краснодара','Воробьев может оформить дубль',
                     'Вратарь спас! Какой гол мог быть','Реклама: гол!','Как забить гол?']:
            with self.subTest(text=text):self.assertFalse(self.check(clip=replace(self.clip,text=text)))

    def test_parallel_match_needs_identity_and_foreign_team_is_rejected(self):
        active=[dict(home='Зенит',away='Рубин',status='live')]
        self.assertFalse(self.check(active=active))
        self.assertTrue(self.check(active=active,clip=replace(self.clip,text='Пушка Краснодара!')))
        self.assertFalse(self.check(active=active,clip=replace(self.clip,text='Гол Рубина!')))

    def test_complete_path_and_domestic_channel_required(self):
        for change in [dict(match_goals=[]),dict(match_score=[9,0]),dict(competition='Первая лига')]:
            job=dict(self.job,**change)
            self.assertFalse(temporal_matches(self.clip,job,[job],[self.clip],self.now))
        self.assertFalse(self.check(clip=replace(self.clip,channel='idmanvideo')))

    def test_historical_posts_gain_no_wrong_match(self):
        jobs={};posts={}
        for path in (Path(__file__).parent/'fixtures').glob('matchpremier*.json'):
            data=json.loads(path.read_text(encoding='utf-8'))
            for j in data.get('jobs',[]):
                if all(k in j for k in ('goal','created','kickoff')):
                    jobs[(j['kickoff'],tuple(j['goal']['score']),j['goal']['player'])]=j
            for p in data.get('posts',[]):
                stamp=p.get('timestamp');number=p.get('post_id',p.get('id'));text=p.get('text',p.get('caption'))
                if number and isinstance(stamp,(int,float)) and text:
                    posts[number]=Clip('matchpremier',number,stamp,text,'https://cdn1.telesco.pe/file/fixture.mp4')
        expected={30100,30103,30104,30105,30107,30110,30114,30115,30117,30119,30124,30125,30134,30137,30143,30144,30179,30180}
        count=0; recovered=0
        for number,clip in posts.items():
            existing=[key for key,j in jobs.items() if matches_goal(clip,j,clip.timestamp+600)]
            temporal=[key for key,j in jobs.items() if temporal_matches(clip,j,list(jobs.values()),list(posts.values()),clip.timestamp+600)]
            if number in expected:
                self.assertEqual(len(existing),1,number);count+=1
                self.assertTrue(set(temporal)<=set(existing),number)
                # Real timestamps, deliberately stripped identities: exercise
                # the new fallback, not merely the already working captions.
                anonymous=replace(clip,text='Какая пушка!')
                altered=[anonymous if c.link==clip.link else c for c in posts.values()]
                inferred=[key for key,j in jobs.items() if temporal_matches(anonymous,j,list(jobs.values()),altered,clip.timestamp+600)]
                self.assertTrue(set(inferred)<=set(existing),number)
                recovered+=bool(inferred)
            else:self.assertEqual(temporal,[],number)
        self.assertEqual(count,18)
        self.assertGreaterEqual(recovered,8)


class TimingWorkerTests(unittest.TestCase):
    setUp=fixtures.VideoFixture.setUp
    tearDown=fixtures.VideoFixture.tearDown
    queue=fixtures.VideoFixture.queue
    row=fixtures.VideoFixture.row
    poll=fixtures.VideoFixture.poll

    def prepare(self):
        self.queue()
        self.clip=replace(self.clip,text='Какая пушка!',timestamp=self.now[0]+60)
        self.now[0]+=120

    def test_worker_records_time_reason(self):
        self.prepare();self.poll()
        self.assertEqual(self.row()[-1],'attached')
        with self.store.db() as db:
            detail=db.execute('SELECT detail FROM goal_video_diagnostics WHERE message_id=55').fetchone()[0]
        self.assertIn('time_window',detail)

    def test_attached_competing_card_is_not_ignored(self):
        self.prepare()
        with self.store.db() as db:
            row=self.row();payload=json.loads(row[5]);payload['goal']['score']=[2,0]
            db.execute('INSERT INTO goal_video_jobs VALUES (?,?,?,?,?,?,?)',(*row[:1],56,*row[2:5],json.dumps(payload),'attached'))
        self.poll();self.assertEqual(self.edits,[])

    def test_new_goal_during_download_cancels_temporal_edit(self):
        self.prepare()
        def download(url):
            with self.store.db() as db:
                row=db.execute('SELECT * FROM goal_video_jobs WHERE message_id=55').fetchone()
                payload=json.loads(row[5]);payload['goal']['score']=[2,0]
                db.execute('INSERT INTO goal_video_jobs VALUES (?,?,?,?,?,?,?)',(*row[:1],56,*row[2:5],json.dumps(payload),'attached'))
            return fixtures.MP4
        self.videos.download=download
        self.poll();self.assertEqual(self.edits,[])

    def test_failed_fresh_source_check_does_not_upload(self):
        self.prepare()
        def download(url):
            self.source.errors={'matchpremier':'network_error'}
            return fixtures.MP4
        self.videos.download=download
        self.poll();self.assertEqual(self.edits,[])
