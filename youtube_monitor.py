"""One fixed-channel YouTube monitor, durable delivery journal, no history flood.

Only /videos entries qualify. RSS dates have a metadata fallback. Initialization establishes a
baseline. A network timeout after a send is quarantined, never blindly retried.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import time
import urllib.request
import xml.etree.ElementTree as ET

from common import STATE, APIError, load_config
from youtube_media import ROOT, CHANNEL_ID, CHANNEL_URL, ID, Ineligible, listing, metadata, prepare
from youtube_telegram import Publisher, units

SUFFIX=re.compile(r'\s*[|｜]\s*Альфа[-–— ]Банк\s+РПЛ\s+20\d{2}/(?:20)?\d{2}[^\n]*',re.I)


def clean(value):
    return SUFFIX.sub('',value.replace('\r\n','\n')).strip()


def chunks(value, limit):
    if limit<2:raise ValueError('chunk_limit_too_small')
    result=[]
    while value:
        count=0;end=0
        for ch in value:
            size=2 if ord(ch)>0xFFFF else 1
            if count+size>limit:break
            count+=size;end+=1
        if end<len(value):
            boundary=max(value.rfind('\n',0,end),value.rfind(' ',0,end))
            if boundary>0:end=boundary+1
        result.append(value[:end]);value=value[end:]
    return result


def caption_parts(title, description, video_id):
    # Descriptions contain promotion/social links: keep only chapter lines.
    timing=re.compile(r'^\s*(?:\d{1,2}:)?\d{1,3}:[0-5]\d(?=\s|$)')
    lines=[line.strip() for line in description.splitlines() if timing.match(line)]
    value='\n\n'.join(filter(None,(clean(title),'\n'.join(lines),'https://www.youtube.com/watch?v='+video_id)))
    first=chunks(value,1024)[0]
    return first,chunks(value[len(first):],4096)


def feed():
    url='https://www.youtube.com/feeds/videos.xml?channel_id='+CHANNEL_ID
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Bubus-YouTube-Monitor/1.0'}),timeout=20) as r:
        raw=r.read(1_000_001)
    if len(raw)>1_000_000:raise ValueError('feed_too_large')
    return parse_feed(raw)


def parse_feed(raw):
    root=ET.fromstring(raw);ns={'a':'http://www.w3.org/2005/Atom','yt':'http://www.youtube.com/xml/schemas/2015'}
    # YouTube omits the UC prefix at feed level but keeps it on entries.
    if root.findtext('yt:channelId',namespaces=ns) not in (CHANNEL_ID,CHANNEL_ID[2:]):
        raise ValueError('wrong_feed_channel')
    entries={}
    for e in root.findall('a:entry',ns):
        video_id=e.findtext('yt:videoId',namespaces=ns)
        if not ID.fullmatch(video_id or '') or e.findtext('yt:channelId',namespaces=ns)!=CHANNEL_ID:
            raise ValueError('wrong_feed_entry')
        stamp=datetime.fromisoformat(e.findtext('a:published',namespaces=ns).replace('Z','+00:00'))
        if stamp.tzinfo is None:raise ValueError('naive_feed_date')
        entries[video_id]=stamp.timestamp()
    if not entries:raise ValueError('feed_empty')
    return entries


def bound_chat():
    with sqlite3.connect((STATE/'bot.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as db:
        row=db.execute("SELECT value FROM settings WHERE key='chat_id'").fetchone()
    chat=json.loads(row[0]) if row else None
    if type(chat) is not int or chat==0:raise ValueError('no_bound_chat')
    return chat


class Monitor:
    def __init__(self, root=ROOT, clock=time.time):
        self.root=Path(root);self.clock=clock;self.root.mkdir(parents=True,exist_ok=True)
        with self.db() as db:
            db.executescript('''
              CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS videos(
                id TEXT PRIMARY KEY,status TEXT NOT NULL,discovered REAL NOT NULL,published REAL,
                attempts INTEGER NOT NULL DEFAULT 0,next_try REAL NOT NULL DEFAULT 0,error TEXT,
                first_message INTEGER,completed REAL);
              CREATE TABLE IF NOT EXISTS deliveries(
                video_id TEXT NOT NULL,seq INTEGER NOT NULL,kind TEXT NOT NULL,payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',message_id INTEGER,
                PRIMARY KEY(video_id,seq));
            ''')

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.root/'monitor.sqlite3',timeout=30)
        try:
            with db:
                db.row_factory=sqlite3.Row;db.execute('PRAGMA journal_mode=WAL');yield db
        finally:db.close()

    def get(self,key,default=None):
        with self.db() as db:
            row=db.execute('SELECT value FROM meta WHERE key=?',(key,)).fetchone()
            return json.loads(row[0]) if row else default

    def put(self,key,value):
        with self.db() as db:db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',(key,json.dumps(value)))

    def initialize(self, chat, entries, regular_ids):
        if type(chat) is not int or chat==0:raise ValueError('invalid_destination')
        if not entries or not regular_ids:raise ValueError('cannot_initialize_without_sources')
        with self.db() as db:
            if db.execute("SELECT 1 FROM meta WHERE key='started'").fetchone():raise ValueError('already_initialized')
            now=self.clock()
            for key,value in [('started',now),('chat_id',chat),('last_poll',now)]:
                db.execute('INSERT INTO meta VALUES (?,?)',(key,json.dumps(value)))
            for vid in set(entries)|set(regular_ids):
                if not ID.fullmatch(vid):raise ValueError('invalid_baseline_id')
                db.execute('INSERT INTO videos(id,status,discovered,published,error) VALUES (?,?,?,?,?)',
                           (vid,'baseline',now,entries.get(vid),'existing_before_activation'))

    def recover(self):
        with self.db() as db:
            db.execute("UPDATE deliveries SET status='uncertain' WHERE status='sending'")
            db.execute("UPDATE videos SET status='uncertain',error='restart_during_send' WHERE id IN (SELECT video_id FROM deliveries WHERE status='uncertain')")
            db.execute("UPDATE videos SET status='pending' WHERE status='preparing'")

    def scan(self, entries, regular_ids):
        started=self.get('started')
        if started is None:raise ValueError('initialize_required')
        now=self.clock()
        # /videos membership excludes Shorts even when the RSS feed includes them.
        # Unknown publication times are checked before any download/publication.
        with self.db() as db:
            for vid in regular_ids:
                if not ID.fullmatch(vid):raise ValueError('invalid_video_id')
                published=entries.get(vid)
                status='pending' if published is None or started<=published<=now+300 else 'baseline'
                db.execute('INSERT OR IGNORE INTO videos(id,status,discovered,published) VALUES (?,?,?,?)',
                           (vid,status,now,published))
                if published is not None:
                    db.execute("UPDATE videos SET published=? WHERE id=? AND published IS NULL AND status='pending'",(published,vid))
            db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',('last_poll',json.dumps(now)))
            db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',('source_error',json.dumps(None)))

    def work(self, publisher, prepare_fn=prepare, metadata_fn=metadata):
        with self.db() as db:
            row=db.execute("SELECT * FROM videos WHERE status IN ('pending','ready') AND next_try<=? ORDER BY coalesce(published,discovered),id LIMIT 1",(self.clock(),)).fetchone()
        if row is None:return False
        vid=row['id']
        if row['status']=='pending':
            with self.db() as db:
                db.execute("UPDATE videos SET status='preparing',attempts=attempts+1 WHERE id=?",(vid,))
            try:
                info=metadata_fn(vid,self.root)
                published=row['published'] or info.get('timestamp')
                if type(published) not in (int,float):
                    self.retry(vid,'publication_date_unknown')
                    return True
                if published < self.get('started'):
                    raise Ineligible('published_before_activation_or_date_unknown')
                if published > self.clock()+300:raise Ineligible('future_publication')
                prepared=prepare_fn(vid,self.root)
                first,continuation=caption_parts(prepared['title'],prepared.get('description',''),vid)
                packets=[]
                for i,part in enumerate(prepared['parts']):
                    caption=first if i==0 else f'Часть {i+1}/{len(prepared["parts"])}\nhttps://www.youtube.com/watch?v={vid}'
                    entities=[dict(type='bold',offset=0,length=units(clean(prepared['title'])))] if i==0 and clean(prepared['title']) else []
                    packets.append(('video',dict(part,caption=caption,caption_entities=entities)))
                packets.extend(('text',dict(text=t)) for t in continuation)
                if not packets:raise ValueError('empty_preparation')
                with self.db() as db:
                    for seq,(kind,payload) in enumerate(packets):
                        db.execute('INSERT INTO deliveries(video_id,seq,kind,payload) VALUES (?,?,?,?)',
                                   (vid,seq,kind,json.dumps(payload,ensure_ascii=False)))
                    db.execute("UPDATE videos SET status='ready',error=NULL,published=? WHERE id=?",(published,vid))
            except Ineligible as error:
                with self.db() as db:db.execute("UPDATE videos SET status='skipped',error=? WHERE id=?",(str(error),vid))
                return True
            except Exception:
                self.retry(vid,'download_or_validation_failed')
                return True
        self.deliver(vid,publisher)
        return True

    def retry(self,vid,reason,wait=None):
        with self.db() as db:
            attempts=db.execute('SELECT attempts FROM videos WHERE id=?',(vid,)).fetchone()[0]
            has_parts=db.execute('SELECT 1 FROM deliveries WHERE video_id=?',(vid,)).fetchone()
            status='failed' if attempts>=12 else 'ready' if has_parts else 'pending'
            db.execute('UPDATE videos SET status=?,error=?,next_try=? WHERE id=?',
                       (status,reason,self.clock()+(wait or min(3600,60*2**min(attempts,6))),vid))

    def deliver(self,vid,publisher):
        with self.db() as db:
            parts=db.execute('SELECT * FROM deliveries WHERE video_id=? ORDER BY seq',(vid,)).fetchall()
            first=db.execute('SELECT first_message FROM videos WHERE id=?',(vid,)).fetchone()[0]
        for part in parts:
            if part['status']=='sent':continue
            if part['status']!='pending':return
            payload=json.loads(part['payload'])
            if part['kind']=='video':
                path=self.root/'media'/vid/payload['file']
                expected=(self.root/'media').resolve()/vid
                if not re.fullmatch(r'part-\d{3}\.mp4',payload['file']) or path.is_symlink() or path.resolve().parent!=expected or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=payload['sha256']:
                    with self.db() as db:db.execute("UPDATE videos SET status='failed',error='prepared_video_changed' WHERE id=?",(vid,))
                    return
            # Commit the attempt BEFORE touching Telegram. A crash or timeout
            # leaves an uncertain delivery for manual reconciliation.
            with self.db() as db:
                changed=db.execute("UPDATE deliveries SET status='sending' WHERE video_id=? AND seq=? AND status='pending'",(vid,part['seq'])).rowcount
            if not changed:return
            try:
                result=(publisher.video(path,payload['caption'],payload,reply_to=first)
                        if part['kind']=='video' else publisher.text(payload['text'],reply_to=first))
                if type(result.get('message_id')) is not int:raise APIError('delivery_unconfirmed')
            except Exception as error:
                definite=isinstance(error,APIError) and type(error.code) is int and 400<=error.code<500 and error.code!=408
                with self.db() as db:
                    db.execute('UPDATE deliveries SET status=? WHERE video_id=? AND seq=?',
                               ('pending' if definite else 'uncertain',vid,part['seq']))
                    db.execute('UPDATE videos SET status=?,error=?,attempts=attempts+1 WHERE id=?',
                               ('ready' if definite else 'uncertain','telegram_rejected' if definite else 'telegram_delivery_uncertain',vid))
                if definite:
                    if error.code==429:self.retry(vid,'telegram_rate_limit',max(60,error.retry_after))
                    else:
                        with self.db() as db:db.execute("UPDATE videos SET status='failed' WHERE id=?",(vid,))
                return
            with self.db() as db:
                message=result['message_id']
                db.execute("UPDATE deliveries SET status='sent',message_id=? WHERE video_id=? AND seq=?",(message,vid,part['seq']))
                if first is None:
                    first=message;db.execute('UPDATE videos SET first_message=? WHERE id=?',(first,vid))
            time.sleep(1.1)
        with self.db() as db:db.execute("UPDATE videos SET status='published',completed=?,error=NULL WHERE id=?",(self.clock(),vid))

    def status(self):
        with self.db() as db:
            counts=dict(db.execute('SELECT status,count(*) FROM videos GROUP BY status').fetchall())
        return dict(initialized=self.get('started') is not None,last_poll=self.get('last_poll'),
                    source_error=self.get('source_error'),counts=counts)

    def cleanup(self):
        media=(self.root/'media').resolve()
        with self.db() as db:
            rows=db.execute("SELECT id FROM videos WHERE status='published' AND completed<?",(self.clock()-3*86400,)).fetchall()
        for row in rows:
            path=media/row['id']
            if ID.fullmatch(row['id']) and path.resolve().parent==media and not path.is_symlink() and path.is_dir():
                shutil.rmtree(path)


def poll(monitor):
    try:
        entries=feed()
    except OSError as exc:
        # /videos and per-video metadata both check channel identity.
        print('RSS unavailable; checking channel listing:',type(exc).__name__,flush=True)
        entries={}
    videos=listing(monitor.root)
    if not videos:raise ValueError('channel_listing_empty')
    monitor.scan(entries,videos)


def serve(monitor, publisher):
    monitor.recover();future=None;last=0
    with ThreadPoolExecutor(max_workers=1) as pool:
        while True:
            if bound_chat()!=monitor.get('chat_id'):raise ValueError('destination_changed_reinitialize_explicitly')
            now=time.time()
            if now-last>=60:
                try:
                    poll(monitor);monitor.cleanup()
                except Exception as exc:
                    reason=str(exc) if str(exc) in ('wrong_feed_channel','wrong_feed_entry','channel_identity_changed','channel_listing_empty','media_command_failed') else type(exc).__name__
                    monitor.put('source_error',reason)
                last=now
                print(json.dumps(monitor.status(),ensure_ascii=False),flush=True)
            if future is None or future.done():
                if future is not None:
                    try:
                        future.result()
                        if monitor.get('worker_error'):monitor.put('worker_error',None)
                    except Exception:
                        monitor.recover()
                        monitor.put('worker_error','worker_failed')
                future=pool.submit(monitor.work,publisher)
            time.sleep(2)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--initialize',action='store_true')
    parser.add_argument('--serve',action='store_true')
    parser.add_argument('--status',action='store_true')
    args=parser.parse_args();monitor=Monitor()
    lock=None
    if args.initialize or args.serve:
        import fcntl
        lock=(monitor.root/'process.lock').open('a')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if args.initialize:
        monitor.initialize(bound_chat(),feed(),listing());print(json.dumps(monitor.status()));return
    if args.serve:
        if not monitor.get('started'):raise ValueError('initialize_required')
        target=monitor.get('chat_id')
        serve(monitor,Publisher(load_config()['token'],target,lambda:bound_chat()==target))
    else:print(json.dumps(monitor.status(),ensure_ascii=False))


if __name__=='__main__':main()
