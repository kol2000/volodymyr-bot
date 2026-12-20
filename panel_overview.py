"""Read-only Control Center snapshots; no Telegram, model, or recovery calls."""
from collections import Counter
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
import time

SERVICES={
    'volodymyr-bot.service':'Основной Бубус',
    'volodymyr-panel.service':'Control Center',
    'bubus-youtube-monitor.service':'YouTube РПЛ',
    'bubus-desktop-worker.service':'Загрузчик Telegram',
    'bubus-telegram-desktop.service':'Telegram Desktop',
}
TIMERS={
    'bubus-forecast-cycle.timer':'Прогнозы и результаты',
    'bubus-forecast-weekly.timer':'Недельный отчёт прогнозов',
    'bubus-chat-awards.timer':'Премия Бубуса',
    'bubus-chat-memory.timer':'В этот день',
    'bubus-expansion-refresh.timer':'История ЛЕ / Кубка / сборных',
    'bubus-health.timer':'Самодиагностика',
}
MODELS=[('АПЛ','V8'),('Ла Лига','V8'),('Серия А','V8'),('Бундеслига','V8'),
        ('Лига 1','V8'),('РПЛ','Ensemble50 / V9'),('Лига чемпионов','Poisson12 / Elo V30'),
        ('Лига Европы','UEL-Math-v1'),('Кубок России','RussianCup-Math-v1'),('Сборные','National-Math-v1 / Elo40')]


def read_json(path):
    if path.stat().st_size>4*1024*1024:raise ValueError('snapshot_too_large')
    return json.loads(path.read_text(encoding='utf-8'))


def connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=3)


def safe_text(value,limit=300):
    text=str(value)
    text=re.sub(r'https?://\S+','[адрес скрыт]',text)
    text=re.sub(r'\b\d{6,}:[\w-]{20,}\b','[секрет скрыт]',text)
    return text[:limit]


def system_units():
    names={**SERVICES,**TIMERS}
    raw=subprocess.run(['systemctl','show',*names,'--no-pager',
        '--property=Id,LoadState,ActiveState,SubState,NextElapseUSecRealtime,LastTriggerUSec'],
        capture_output=True,text=True,timeout=5,check=True,env={**os.environ,'TZ':'UTC','LC_ALL':'C'}).stdout
    found={}
    for block in raw.strip().split('\n\n'):
        props=dict(line.split('=',1) for line in block.splitlines() if '=' in line)
        key=props.get('Id')
        if key not in names:continue
        def stamp(field):
            try:return datetime.strptime(props[field],'%a %Y-%m-%d %H:%M:%S %Z').replace(tzinfo=__import__('datetime').timezone.utc).timestamp()
            except (ValueError,KeyError):return None
        found[key]=dict(id=key,name=names[key],state=props.get('ActiveState','unknown') if props.get('LoadState')=='loaded' else 'not-found',
                        substate=props.get('SubState',''),next=stamp('NextElapseUSecRealtime'),last=stamp('LastTriggerUSec'))
    return [found.get(key,dict(id=key,name=name,state='unknown',next=None,last=None)) for key,name in names.items()]


class Overview:
    def __init__(self,db,units=system_units,clock=time.time):
        self.path=Path(db);self.state=self.path.parent;self.units=units;self.clock=clock
        self.lock=threading.Lock();self.cached=None;self.cached_at=0

    def read(self):
        with self.lock:
            if self.cached is not None and self.clock()-self.cached_at<15:return self.cached
            data=dict(checked=self.clock(),errors=[])
            for name,loader in [('units',self.units),('health',self.health),('youtube',self.youtube),
                                ('chat',self.chat),('forecasts',self.forecasts)]:
                try:data[name]=dict(available=True,data=loader())
                except Exception:
                    data[name]=dict(available=False,data=None)
                    data['errors'].append(name)
            try:
                status=read_json(self.state/'health.json')
                report=read_json(self.state/'audit/analysis.json')
                daily=self.state/'audit/latest.json'
                data['audit']=dict(status={k:status.get(k) for k in ('checked','expires','events','version','critical','warnings','matches','active_matches','coverage','last_backup','prompt','video_queue')},
                    ai=report['ai'],v8=report['v8']['periods'],checked=report['checked'],
                    football=report['football'],daily=read_json(daily) if daily.exists() else None)
            except (OSError,ValueError,TypeError,KeyError):
                data['audit']=None
            self.cached=data;self.cached_at=self.clock();return data

    def health(self):
        source=read_json(self.state/'health/report.json')
        return dict(checked=source['checked'],components=[dict(name=safe_text(k,60),status=v.get('status','unknown'),
                    detail=safe_text(v.get('detail','')),checked=v.get('checked')) for k,v in source['components'].items()])

    def youtube(self):
        with closing(connect(self.state/'youtube_monitor/monitor.sqlite3')) as db:
            meta={k:json.loads(v) for k,v in db.execute('SELECT key,value FROM meta')}
            counts=dict(db.execute('SELECT status,count(*) FROM videos GROUP BY status'))
            rows=db.execute("SELECT v.id,v.status,v.discovered,v.completed,d.payload FROM videos v LEFT JOIN deliveries d ON d.video_id=v.id AND d.seq=0 WHERE v.status!='baseline' ORDER BY v.discovered DESC LIMIT 10").fetchall()
        recent=[]
        for vid,status,created,completed,payload in rows:
            if not re.fullmatch(r'[A-Za-z0-9_-]{11}',vid):continue
            title=(json.loads(payload or '{}').get('caption') or vid).split('\n')[0]
            recent.append(dict(id=vid,title=title[:150],status=status,created=created,completed=completed))
        return dict(initialized=bool(meta.get('started')),last_poll=meta.get('last_poll'),
                    source_error=bool(meta.get('source_error')),worker_error=bool(meta.get('worker_error')),
                    counts=counts,recent=recent)

    def chat(self):
        with closing(connect(self.path)) as db:
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            row=db.execute("SELECT value FROM settings WHERE key='chat_id'").fetchone()
            chat=json.loads(row[0]) if row else None
            result=dict(connected=bool(chat),video_jobs={},memory=None,archive=None,models={})
            if 'goal_video_jobs' in tables:
                cols={r[1] for r in db.execute('PRAGMA table_info(goal_video_jobs)')}
                if 'chat_id' in cols:
                    result['video_jobs']=dict(db.execute('SELECT status,count(*) FROM goal_video_jobs WHERE chat_id=? GROUP BY status',(chat,)))
            if 'personal_facts' in tables:
                counts=dict(db.execute('SELECT status,count(*) FROM personal_facts WHERE chat_id=? AND expires>? GROUP BY status',(chat,self.clock())))
                people=db.execute('SELECT count(DISTINCT user_id) FROM personal_facts WHERE chat_id=? AND expires>?',(chat,self.clock())).fetchone()[0]
                result['memory']=dict(people=people,counts=counts)
            if 'chat_archive' in tables:
                row=db.execute('SELECT count(*),min(timestamp),max(timestamp) FROM chat_archive WHERE chat_id=?',(chat,)).fetchone()
                result['archive']=dict(messages=row[0],first=row[1],last=row[2])
        try:
            config=read_json(self.state/'config.json')
            result['models']={key:safe_text(config.get(key,default),100) for key,default in [('model','Не задана'),('vision_model','gemma3:4b')]}
        except (OSError,ValueError):pass
        return result

    def forecasts(self):
        # Reuse the audited selector and checksum validation, never count raw files
        # as independent forecasts or mix conflicting model families.
        from forecast_cycle import report
        from forecast_report_selection import select
        from forecast_service import identity,model_family
        folder=self.state/'football_forecasts'
        if not (folder/'observations').is_dir():raise ValueError('journal_missing')
        rows=select(folder);groups=report(folder)
        future=[r for r in rows if r['kickoff']>self.clock()]
        recent=sorted(future,key=lambda r:r['kickoff'])[:200]
        return dict(groups=groups,total=len(rows),upcoming=len(future),models=[dict(competition=c,model=m) for c,m in MODELS],
                    families=dict(Counter(model_family(r) for r in rows)),
                    matches=[dict(home=r['home'],away=r['away'],competition=r['competition'],kickoff=r['kickoff'],
                                  time_verified='франц' not in r['competition'].casefold(),
                                  score=r['score'],model=r.get('model_version',r['method'])) for r in recent])
