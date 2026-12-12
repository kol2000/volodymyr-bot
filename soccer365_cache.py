"""One serialized upstream connection across Linux services. Only public HTML."""
from contextlib import contextmanager, closing
import sqlite3
import threading
import time
import zlib

import soccer365_cooldown as gate
from live_football import FootballError

_lock = threading.Lock()


def path():
    return gate.FILE.with_name('soccer365_cache.sqlite3')


@contextmanager
def connection():
    path().parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path(), timeout=3)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS pages(url TEXT PRIMARY KEY, expires REAL, body BLOB)')
        db.execute('CREATE TABLE IF NOT EXISTS metrics(hour INTEGER PRIMARY KEY, requests INTEGER, hits INTEGER, failures INTEGER)')
        yield db


def metric(db, name):
    hour = int(time.time() // 3600)
    with db:
        db.execute('INSERT OR IGNORE INTO metrics VALUES (?,0,0,0)', (hour,))
        db.execute(f'UPDATE metrics SET {name}={name}+1 WHERE hour=?', (hour,))
        db.execute('DELETE FROM metrics WHERE hour<?', (hour-168,))


def read(db, url):
    row = db.execute('SELECT body FROM pages WHERE url=? AND expires>?', (url,time.time())).fetchone()
    if row:
        try:
            return zlib.decompress(row[0]).decode()
        except (zlib.error,UnicodeError):
            return None


def cached(url):
    if not gate.enabled():return None
    try:
        if path().exists():
            with closing(sqlite3.connect(path().as_uri()+'?mode=ro', uri=True)) as db:
                return read(db,url)
    except sqlite3.Error:
        return None


@contextmanager
def upstream():
    with _lock, gate.FILE.with_suffix('.lock').open('a') as lock:
        try:
            import fcntl
        except ImportError:  # Windows unit tests
            pass
        else:
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def get(url, download, lifetime):
    if not gate.enabled():raise FootballError('soccer365_disabled')
    try:
        with connection() as db:
            page = read(db, url)
            if page is not None:
                metric(db, 'hits')
                return page
            gate.check()
            with upstream():
                page = read(db, url)
                if page is not None:
                    metric(db, 'hits')
                    return page
                gate.check()
                metric(db, 'requests')
                try:
                    page = download(url)
                except FootballError:
                    metric(db, 'failures')
                    raise
                now = time.time()
                ttl = lifetime(url,page,now)
                if ttl > 0:
                    with db:
                        db.execute('DELETE FROM pages WHERE expires<=?', (now,))
                        db.execute('INSERT OR REPLACE INTO pages VALUES(?,?,?)',
                                   (url, now+ttl, zlib.compress(page.encode(), 1)))
                        db.execute('DELETE FROM pages WHERE url IN (SELECT url FROM pages ORDER BY expires DESC LIMIT -1 OFFSET 384)')
                return page
    except (OSError, sqlite3.Error) as exc:
        raise FootballError('soccer365_cache_unavailable') from exc
