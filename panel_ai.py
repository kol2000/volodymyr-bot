"""Authenticated AI panel. Only bounded aggregates cross the HTTP boundary."""
import concurrent.futures
import contextlib
import json
import math
import os
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import ai_performance
import mood
import quality_stats
from model_router import SECONDARY_MODEL, SECONDARY_URL
from persona import STYLES
from quality_report import LABELS
from searxng_search import SEARCH_URL

ROOT = Path(__file__).resolve().parent
MSK = timezone(timedelta(hours=3))
DAY = 86400


def read_db(path):
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=1)


def valid_model(name):
    return isinstance(name,str) and re.fullmatch(r'[\w.:/-]{1,120}',name) and not re.search(
        r'(?i)secret|token|password|sk-|[\w-]{40,}',name)


def service(url, allowed):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):
            return None
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        with opener.open(url,timeout=2) as response:
            if allowed is None:
                return dict(ok=response.read(12).strip()==b'OK')
            models = json.loads(response.read(256000))['models']
            return dict(ok=True,loaded=[m['name'] for m in models if m.get('name') in allowed])
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return dict(ok=False)


def performance(db, chat, now):
    rows = db.execute('SELECT outcome,metrics FROM quality_runs WHERE chat_id=? AND created>=? ORDER BY id DESC LIMIT 2000',
                      (chat,now-DAY)).fetchall()
    latency, switches, errors, calls, changes = [],0,0,0,0
    for outcome, raw in rows:
        metrics = json.loads(raw)
        if outcome=='sent' and 'total_seconds' in metrics:
            latency.append(metrics.get('queue_seconds',0)+metrics['total_seconds'])
        switches += int(bool(metrics.get('model_switch')))
        changes += int(bool(metrics.get('route_changes')))
        errors += metrics.get('model_errors',0)
        calls += metrics.get('model_calls',0)
    latency.sort()
    def pct(p):
        return round(latency[math.ceil(p*len(latency))-1],2) if latency else None
    return dict(count=len(latency),avg=round(statistics.mean(latency),2) if latency else None,
                p50=pct(.5),p95=pct(.95),reserve=switches,changes=changes,errors=errors,calls=calls)


def routes(path,now):
    with contextlib.closing(read_db(path)) as db:
        rows=db.execute('SELECT route,status,metrics FROM inference_events WHERE created>=?',(now-DAY,)).fetchall()
    counts=Counter()
    tokens=seconds=0
    for route,status,raw in rows:
        if route not in ('primary','secondary','vision'):
            continue
        counts[route]+=1
        if status!='response_received':
            counts['errors']+=1
            continue
        data=json.loads(raw)
        if data.get('generation_seconds',0)>0 and data.get('output_tokens',0)>0:
            tokens+=data['output_tokens']
            seconds+=data['generation_seconds']
    return dict(counts,speed=round(tokens/seconds,1) if seconds else None)


def ratings(db,chat,now):
    groups=quality_stats.cohorts(SimpleNamespace(db=lambda:contextlib.nullcontext(db)),chat,now)
    days=[datetime.fromtimestamp(now,MSK).date()-timedelta(days=i) for i in reversed(range(30))]
    points={day:[day.strftime('%d.%m'),0,0,0,0] for day in days}
    start=datetime.combine(days[0],datetime.min.time(),MSK).timestamp()
    for stamp,plus,minus in db.execute('''SELECT m.timestamp,sum(v.direction=1),sum(v.direction=-1)
            FROM messages m LEFT JOIN salary_votes v USING(chat_id,message_id)
            WHERE m.chat_id=? AND m.rateable=1 AND m.human=0 AND m.timestamp BETWEEN ? AND ?
            GROUP BY m.message_id''',(chat,start,now)):
        point=points[datetime.fromtimestamp(stamp,MSK).date()]
        point[1]+=plus or 0
        point[2]+=minus or 0
        point[3]+=1
        point[4]+=int(bool(plus or minus))
    result={}
    for key,c in groups.items():
        if (key in ('7 дней','30 дней','пред. 7 дней') or key.startswith('тип ') or
                re.fullmatch('версия [a-f0-9]{10}',key) or
                (key.startswith('модель ') and valid_model(key[7:]))):
            result[key]={k:c[k] for k in ('plus','minus','rated','total')}
    return dict(days=list(points.values()),groups=result,
                issues={title:groups['30 дней'][key] for key,title in LABELS.items()})


def benchmark(path):
    if not path.is_file() or path.stat().st_size>500000:
        return None
    data=json.loads(path.read_text(encoding='utf-8'))
    if not re.fullmatch('[a-f0-9]{10}',data['version']):
        return None
    result=dict(version=data['version'],at=path.stat().st_mtime)
    for key in ('routes','guards','samples'):
        rows=data[key]
        result[key]=[sum(not r['errors'] for r in rows),len(rows)]
    return result


def safe_run(state,action,question,settings,config):
    # A separate process: no production DB, archive, credentials, bot token or Telegram client.
    with tempfile.TemporaryDirectory(prefix='bubus-panel-') as name:
        work=Path(name)
        for pattern in ('*.py','*prompt*.txt','dialogue_cases*.json'):
            for path in ROOT.glob(pattern):
                if path.is_file() and not path.is_symlink():
                    shutil.copyfile(path,work/path.name)
        (work/'state').mkdir()
        if action=='check':
            shutil.copytree(ROOT/'tests',work/'tests',ignore=shutil.ignore_patterns('__pycache__','*.sqlite*'))
            shutil.copytree(ROOT/'web_panel',work/'web_panel')
        data=dict(question=question, settings={k:settings[k] for k in
                  ('reply_tone','sarcasm','answer_length','dialogue_models','virtual_mood')},
                  config={k:config[k] for k in ('model','ollama_url')} if action=='preview' else {})
        command = (['quality_benchmark.py','--out','result.json'] if action=='check' else ['panel_preview.py'])
        run=subprocess.run([sys.executable,'-B',*command],cwd=work,input=json.dumps(data),
            capture_output=True,text=True,timeout=120,env=dict(PATH=os.defpath,LANG='C.UTF-8',
            BUBUS_AI_PERF='1',BUBUS_AI_ROUTE_DIALOGUE='1',BUBUS_AI_TELEMETRY='0'))
        if action=='check' and run.returncode in (0,1):
            path=work/'result.json'
            result=benchmark(path)
            if not result or not all(result[k][1] for k in ('routes','guards')):
                raise ValueError()
            temp=state/'ai-check.tmp'
            shutil.copyfile(path,temp)
            temp.replace(state/'ai-check.json')
            return result
        if run.returncode:
            raise ValueError()
        answer=json.loads(run.stdout)
        return dict(answer=str(answer['answer'])[:2200],seconds=float(answer['seconds']))


class AI:
    def __init__(self,db):
        self.db=db
        self.state=db.path.parent
        self.lock=threading.Lock()
        self.action_lock=threading.Lock()
        self.last={}
        self.cached=None

    def config(self):
        data=json.loads((self.state/'config.json').read_text(encoding='utf-8'))
        return dict(model=data['model'],ollama_url=data['ollama_url'].rstrip('/'),
                    vision_model=data.get('vision_model','gemma3:4b'),vision_url=data.get('vision_url'))

    def probe(self,config):
        primary=config['ollama_url']
        vision=(config.get('vision_url') or primary).removesuffix('/api/chat').rstrip('/')
        endpoints={'primary':primary,'secondary':SECONDARY_URL,'vision':vision}
        names={'primary':config['model'],'secondary':SECONDARY_MODEL,'vision':config['vision_model']}
        allowed={n for n in names.values() if valid_model(n)}
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            servers={u:pool.submit(service,u+'/api/ps',allowed) for u in set(endpoints.values())}
            search=pool.submit(service,SEARCH_URL.rsplit('/',1)[0]+'/healthz',None)
        return dict(search=search.result()['ok'],models=[
            dict(role=k,name=names[k] if names[k] in allowed else '—',ok=servers[u].result()['ok'],
                 loaded=names[k] in servers[u].result().get('loaded',[])) for k,u in endpoints.items()])

    def read(self):
        with self.lock:
            now=time.time()
            if self.cached and now-self.cached['at']<10:
                return self.cached
            before=ai_performance.vm_snapshot()
            data=dict(at=now,version=quality_stats.version())
            def read(key,fn):
                try:data[key]=fn()
                except (ValueError,KeyError,TypeError,OSError,sqlite3.Error,AttributeError,IndexError):
                    data[key]=None
            with contextlib.closing(read_db(self.db.path)) as db:
                def setting(key):
                    row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
                    return json.loads(row[0]) if row else None
                chat=setting('chat_id')
                read('mood',lambda:mood.resolve(db,chat,setting('virtual_mood'),now))
                def runtime():
                    r=setting('ai:runtime')
                    if not r or not 0<=now-r['at']<=40:
                        return None
                    return dict(at=float(r['at']),router=bool(r['router']),
                        persona=r['persona'] if r['persona'] in STYLES else None,
                        queues=[[int(size),int(limit),bool(active)] for size,limit,active in r['queues'][:3]])
                read('runtime',runtime)
                read('performance',lambda:performance(db,chat,now))
                read('ratings',lambda:ratings(db,chat,now))
            read('routes',lambda:routes(self.state/'inference.sqlite3',now))
            read('checks',lambda:benchmark(self.state/'ai-check.json') or benchmark(self.state/'ai-stage2/final26.json'))
            read('services',lambda:self.probe(self.config()))
            time.sleep(.15)
            data['resources']=ai_performance.vm_usage(before,ai_performance.vm_snapshot())
            self.cached=data
            return data

    def run(self,action,question):
        if action not in ('check','preview') or not isinstance(question,str) or len(question)>600:
            raise ValueError()
        if action=='preview' and not question.strip():
            raise ValueError()
        if not self.action_lock.acquire(False):
            raise BlockingIOError()
        try:
            now=time.monotonic()
            if now-self.last.get(action,-1000)<(60 if action=='check' else 10):
                raise BlockingIOError()
            self.last[action]=now
            config=self.config() if action=='preview' else {}
            settings=self.db.read()['settings'].copy()
            if action=='preview' and settings['virtual_mood']=='auto':
                with contextlib.closing(read_db(self.db.path)) as db:
                    row=db.execute("SELECT value FROM settings WHERE key='chat_id'").fetchone()
                    settings['virtual_mood']=mood.resolve(db,json.loads(row[0]) if row else None,'auto')
            result=safe_run(self.state,action,question,settings,config)
            self.cached=None
            return result
        finally:
            self.action_lock.release()
