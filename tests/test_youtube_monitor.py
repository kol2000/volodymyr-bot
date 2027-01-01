from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch,Mock

from common import APIError
import youtube_monitor as ym
import youtube_media as media
from youtube_telegram import Publisher,units

OLD='B'*11
NEW='A'*11


class YouTubeTests(unittest.TestCase):
    def test_rss_outage(self):
        with patch.object(ym,'feed',side_effect=TimeoutError),patch.object(ym,'listing',return_value={NEW}):
            ym.poll(self.m)
        self.m.work(self.pub,self.prepared,lambda v,r:{})
        self.assertEqual(self.m.status()['counts']['pending'],1)
        self.assertFalse(self.sent)
        self.m.scan({NEW:900},{NEW})
        self.now+=500
        self.m.work(self.pub,self.prepared,lambda v,r:{})
        self.assertEqual(self.m.status()['counts']['skipped'],1)
        self.assertFalse(self.sent)

    def test_health_grace_only_for_transient_poll_errors(self):
        import health_monitor as h
        with patch.object(h,'unit',return_value='active'),patch.object(h.time,'time',side_effect=lambda:self.now):
            with patch.object(h,'STATE') as state:
                state.__truediv__.return_value=self.root/'monitor.sqlite3'
                self.m.put('source_error','source_poll_failed')
                self.assertEqual(h.youtube_health()['status'],'ok')
                self.m.put('worker_error','worker_failed')
                self.assertEqual(h.youtube_health()['status'],'warn')
                self.m.put('worker_error',None)
                self.now+=600
                self.assertEqual(h.youtube_health()['status'],'warn')

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.now=1000
        self.m=ym.Monitor(self.root,lambda:self.now)
        self.m.initialize(-100,{OLD:900},{OLD})
        self.sleep=patch.object(ym.time,'sleep');self.sleep.start();self.addCleanup(self.sleep.stop)
        self.sent=[]
        self.pub=SimpleNamespace(video=self.video,text=self.text)

    def video(self,path,caption,info,reply_to=None):
        self.sent.append(('video',caption,reply_to));return dict(message_id=len(self.sent))

    def text(self,text,reply_to=None):
        self.sent.append(('text',text,reply_to));return dict(message_id=len(self.sent))

    def add(self):
        self.now=1010;self.m.scan({OLD:900,NEW:1005},{OLD,NEW})

    def metadata(self,vid,root):
        return dict(timestamp=1005)

    def prepared(self,vid,root,description='',parts=1):
        folder=root/'media'/vid;folder.mkdir(parents=True,exist_ok=True);data=b'0000ftyp'+b'x'*30
        result=[]
        for i in range(parts):
            name=f'part-{i:03}.mp4';(folder/name).write_bytes(data)
            result.append(dict(file=name,sha256=hashlib.sha256(data).hexdigest(),duration=10,width=640,height=360))
        return dict(id=vid,title='Голы | Альфа-Банк РПЛ 2026/27',description=description,parts=result)

    def row(self):
        with self.m.db() as db:return dict(db.execute('SELECT * FROM videos WHERE id=?',(NEW,)).fetchone())

    def test_baseline_no_archive_flood_and_no_reset(self):
        self.assertFalse(self.m.work(self.pub));self.assertEqual(self.sent,[])
        with self.assertRaises(ValueError):self.m.initialize(-100,{NEW:1005},{NEW})

    def test_shorts_not_on_videos_tab_are_excluded(self):
        self.now=1010;self.m.scan({OLD:900,NEW:1005},{OLD})
        self.assertFalse(self.m.work(self.pub))

    def test_publish_once_and_restart(self):
        self.add();self.m.work(self.pub,self.prepared,self.metadata)
        self.assertEqual(self.row()['status'],'published');self.assertEqual(len(self.sent),1)
        other=ym.Monitor(self.root,lambda:self.now);other.recover();other.scan({NEW:1005},{NEW})
        self.assertFalse(other.work(self.pub,self.prepared,self.metadata));self.assertEqual(len(self.sent),1)

    def test_long_description_preserved_in_replies(self):
        self.add();description=('00:05 ⚽ Гол & <не HTML>\n'*400)
        self.m.work(self.pub,lambda v,r:self.prepared(v,r,description),self.metadata)
        self.assertGreater(len(self.sent),2)
        self.assertLessEqual(units(self.sent[0][1]),1024)
        self.assertTrue(all(units(p[1])<=4096 for p in self.sent[1:]))
        self.assertTrue(all(p[2]==1 for p in self.sent[1:]))
        merged=''.join(p[1] for p in self.sent)
        self.assertIn(description.strip(),merged);self.assertNotIn('Альфа-Банк',merged)

    def test_only_chapters_and_youtube_link(self):
        description='Смотри топ-5!\n00:05 Гол первый\n01:02:30 Гол второй\nСледи за РПЛ:\nСайт: https://premierliga.ru\nTelegram: https://t.me/premierliga'
        first,rest=ym.caption_parts('Название',description,NEW)
        self.assertEqual(rest,[])
        self.assertEqual(first,'Название\n\n00:05 Гол первый\n01:02:30 Гол второй\n\nhttps://www.youtube.com/watch?v='+NEW)

    def test_no_chapters_means_only_source_link(self):
        self.assertEqual(ym.caption_parts('Название','Подпишись! https://example.com',NEW),
                         ('Название\n\nhttps://www.youtube.com/watch?v='+NEW,[]))

    def test_title_bold_entity_saved_with_delivery(self):
        self.add();self.m.work(self.pub,self.prepared,self.metadata)
        with self.m.db() as db:
            payload=json.loads(db.execute('SELECT payload FROM deliveries WHERE video_id=? AND seq=0',(NEW,)).fetchone()[0])
        self.assertEqual(payload['caption_entities'],[dict(type='bold',offset=0,length=4)])

    def test_segments_stay_in_order(self):
        self.add();self.m.work(self.pub,lambda v,r:self.prepared(v,r,parts=3),self.metadata)
        self.assertEqual([x[0] for x in self.sent],['video']*3)
        self.assertIn('Часть 2/3',self.sent[1][1]);self.assertEqual(self.sent[2][2],1)

    def test_timeout_not_retried(self):
        self.add();self.pub.video=Mock(side_effect=APIError('timeout'))
        self.m.work(self.pub,self.prepared,self.metadata)
        self.assertEqual(self.row()['status'],'uncertain')
        self.now+=86400;self.m.recover();self.assertFalse(self.m.work(self.pub,self.prepared,self.metadata))
        self.assertEqual(self.pub.video.call_count,1)

    def test_second_part_timeout_preserves_first(self):
        self.add();self.pub.video=Mock(side_effect=[dict(message_id=55),APIError('timeout')])
        self.m.work(self.pub,lambda v,r:self.prepared(v,r,parts=2),self.metadata)
        self.assertEqual(self.row()['first_message'],55);self.assertEqual(self.row()['status'],'uncertain')
        self.m.recover();self.assertFalse(self.m.work(self.pub,self.prepared,self.metadata))

    def test_rate_limit_retries_only_rejected_part(self):
        self.add();self.pub.video=Mock(side_effect=[APIError('rate',429,300),dict(message_id=7)])
        self.m.work(self.pub,self.prepared,self.metadata)
        self.assertEqual(self.row()['status'],'ready');self.assertFalse(self.m.work(self.pub,self.prepared,self.metadata))
        self.now+=301;self.m.work(self.pub,self.prepared,self.metadata)
        self.assertEqual(self.row()['status'],'published');self.assertEqual(self.pub.video.call_count,2)

    def test_restart_during_send_is_uncertain(self):
        self.add()
        with self.m.db() as db:
            db.execute("INSERT INTO deliveries(video_id,seq,kind,payload,status) VALUES (?,0,'video','{}','sending')",(NEW,))
            db.execute("UPDATE videos SET status='ready' WHERE id=?",(NEW,))
        self.m.recover();self.assertEqual(self.row()['status'],'uncertain')

    def test_preparation_failure_backoff(self):
        self.add();bad=Mock(side_effect=media.MediaError('fail'))
        self.m.work(self.pub,bad,self.metadata);self.assertEqual(self.row()['status'],'pending')
        self.assertFalse(self.m.work(self.pub,bad,self.metadata));self.assertEqual(bad.call_count,1)
        self.assertEqual(self.sent,[])

    def test_old_video_rediscovered_after_outage_not_sent(self):
        self.now=1010;self.m.scan({}, {NEW})
        self.m.work(self.pub,self.prepared,lambda v,r:dict(timestamp=100))
        self.assertEqual(self.row()['status'],'skipped');self.assertEqual(self.sent,[])

    def test_hash_change_never_uploaded(self):
        self.add();value=self.prepared(NEW,self.root)
        payload=dict(value['parts'][0],caption='x');(self.root/'media'/NEW/payload['file']).write_bytes(b'changed')
        with self.m.db() as db:
            db.execute('INSERT INTO deliveries(video_id,seq,kind,payload) VALUES (?,0,?,?)',(NEW,'video',json.dumps(payload)))
            db.execute("UPDATE videos SET status='ready' WHERE id=?",(NEW,))
        self.m.work(self.pub);self.assertEqual(self.row()['status'],'failed');self.assertEqual(self.sent,[])

    def test_suffix_only_removes_matching_line_tail(self):
        self.assertEqual(ym.clean('Название | Альфа-Банк РПЛ 2026/27\nДругой текст'),'Название\nДругой текст')
        self.assertEqual(ym.clean('Название | другое дополнение'),'Название | другое дополнение')

    def test_unicode_chunks_lossless(self):
        value='⚽🙂'*100+' abc\n'*100
        result=ym.chunks(value,20)
        self.assertEqual(''.join(result),value);self.assertTrue(all(units(x)<=20 for x in result))

    def test_metadata_restrictions(self):
        value=dict(id=NEW,channel_id=media.CHANNEL_ID,availability='public',age_limit=0,live_status='not_live',duration=100,title='Video')
        media.validate_metadata(value,NEW)
        for update in [dict(channel_id='other'),dict(availability='private'),dict(availability='unlisted'),dict(age_limit=18),dict(live_status='is_live'),dict(live_status='was_live'),dict(duration=float('nan'))]:
            with self.assertRaises(media.Ineligible):media.validate_metadata(dict(value,**update),NEW)

    def test_feed_validates_channel_and_date(self):
        raw=f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015"><yt:channelId>{media.CHANNEL_ID}</yt:channelId><entry><yt:channelId>{media.CHANNEL_ID}</yt:channelId><yt:videoId>{NEW}</yt:videoId><published>2026-12-02T10:00:00Z</published></entry></feed>'
        self.assertIn(NEW,ym.parse_feed(raw))
        # Actual public RSS: the root omits UC, entries retain it.
        self.assertIn(NEW,ym.parse_feed(raw.replace(media.CHANNEL_ID,media.CHANNEL_ID[2:],1)))
        with self.assertRaises(ValueError):ym.parse_feed(raw.replace(media.CHANNEL_ID,'other'))

    def test_destination_change_blocks_before_network(self):
        p=Publisher('synthetic',-100,lambda:False)
        with self.assertRaises(APIError):p.text('x',1)
        with self.assertRaises(APIError):p.video(Path('absent'),'x',{})


if __name__=='__main__':unittest.main()
