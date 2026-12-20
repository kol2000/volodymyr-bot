"""Aggregate existing checks, bounded event history and cached analyses."""
from collections import Counter
from contextlib import closing
import json
import subprocess
import time
from common import STATE,ROOT
from health_metrics import atomic
from service_inventory import inventory
from panel_ai import read_db, service, SEARCH_URL
from football_audit import dayof, snapshot
from datetime import timedelta


def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError,ValueError):
        return {}


def analytics(state,now):
    import ai_audit,v8_audit
    folder=state/'audit'
    file=folder/'analysis.json'
    last=read(file)
    if 0<=now-last.get('checked',0)<3600:
        return last
    with closing(read_db(state/'bot.sqlite3')) as db,closing(read_db(state/'inference.sqlite3')) as model:
        ai=ai_audit.report(db,model,now)
        day=dayof(now)
        football={str(n):snapshot(db,day-timedelta(days=n),day-timedelta(days=1)) for n in (1,7,14,30)}
    data=dict(checked=now,ai=ai,v8=v8_audit.report(now),football=football)
    atomic(file,data)
    atomic(folder/'weekly'/f'{day.isocalendar().year}-{day.isocalendar().week:02}.json',ai)
    return data


def aggregate(checks,units,old,now):
    events=old.get('events',[])
    components={}
    for name,value in checks.items():
        status={'ok':'OK','warn':'WARNING','error':'CRITICAL','disabled':'DISABLED','info':'INFO'}.get(value['status'],'UNKNOWN')
        if name=='Soccer365' and status!='OK':
            status='DISABLED' if 'отключ' in value['detail'] else 'INFO'
        previous=old.get('components',{}).get(name,{})
        success=value['checked'] if status=='OK' else previous.get('last_success')
        components[name]=dict(status=status,checked=value['checked'],last_success=success)
        if previous.get('status')!=status:
            events.append(dict(at=now,name=name,status=status))
    counts=Counter(c['status'] for c in components.values())
    failed=[name for name,x in units.items() if x['ActiveState']=='failed']
    if failed and not counts['WARNING']:
        counts['WARNING']+=1
    overall=next((x for x in ('CRITICAL','WARNING','UNKNOWN','INFO') if counts[x]),'OK')
    return dict(status=overall,checked=now,expires=now+900,components=components,
                warnings=counts['WARNING'],critical=counts['CRITICAL'],failed=failed,
                events=events[-120:],units=units)


def publish(checks,state=STATE):
    now=time.time()
    old=read(state/'health.json')
    def put(name,status,detail):
        checks[name]=dict(status=status,detail=detail,checked=now)
    try:
        ok=service(SEARCH_URL.rsplit('/',1)[0]+'/healthz',None)['ok']
        put('SearXNG','ok' if ok else 'warn','Поиск доступен' if ok else 'Временная недоступность поиска')
    except Exception:
        put('SearXNG','warn','Нет ответа, повтор в следующем цикле')
    try:
        data=analytics(state,now)
    except Exception as e:
        put('Аналитика','warn',type(e).__name__+' · сохранён предыдущий отчёт')
        data=read(state/'audit/analysis.json')
    units=inventory()
    with closing(read_db(state/'bot.sqlite3')) as db:
        def setting(key,default):
            row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            return json.loads(row[0]) if row else default
        runtime=setting('ai:runtime',{})
        fresh=0<=now-runtime.get('at',0)<120
        live=setting('livefootball:enabled',False)
        if not live:
            put('Свежесть трансляций','disabled','Трансляции отключены')
        if not setting('livefootball:videos:enabled',True):
            put('Видео голов','disabled','Автозагрузка отключена')
        rows=setting('livefootball:seen:'+str(setting('chat_id',0)),{}).values()
        matches=Counter(r.get('status') for r in rows if r.get('kickoff') and dayof(r['kickoff'])==dayof(now))
        active=sum(r.get('status') in ('live','break') and 0<=now-r.get('kickoff',0)<28800 for r in rows)
        queue=dict(db.execute("SELECT status,count(*) FROM goal_video_jobs WHERE created>? GROUP BY status",(now-86400,)))
    if not fresh:
        put('Очередь ИИ','warn','Телеметрия старше двух минут, проверьте основной процесс')
    summary=aggregate(checks,units,old,now)
    from quality_stats import version
    summary['prompt']=version()
    summary.update(version=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','--short','HEAD'],text=True,timeout=4).strip(),
        database_size=(state/'bot.sqlite3').stat().st_size,active_matches=active,matches=matches,
        ai_queue=sum(q[0] for q in runtime.get('queues',[])) if fresh else None,video_queue=queue,
        coverage={k:checks.get('Полнота прогнозов',{}).get(k) for k in ('expected','missing','unverified')},
        analysis_checked=data.get('checked'),last_backup=read(max((state/'health_backups').glob('*.tar.json'),default=state/'no_manifest')).get('checked'))
    atomic(state/'health.json',summary)
    return summary
