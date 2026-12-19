"""Local read-only reconciliation. Calendar and publication evidence are distinct."""
import json
import statistics
import time
from collections import Counter
from datetime import datetime,timedelta
from math import ceil
from common import STATE
from live_football import MOSCOW
from forecast_service import JOURNAL,competition_kind
from forecast_report_selection import select
from forecast_notifications import confirmed
from health_metrics import atomic
from soccer365_football import live_identity
from sports_identity import competition_key


def dayof(ts):
    return datetime.fromtimestamp(ts,MOSCOW).date()


def key(r):
    return (str(dayof(r['kickoff'])),competition_key(r['competition']) or r['competition'].split(',')[0],
            live_identity(r['home']),live_identity(r['away']))


def snapshot(db,first,last,journal=JOURNAL):
    def setting(k,default):
        row=db.execute('SELECT value FROM settings WHERE key=?',(k,)).fetchone()
        return json.loads(row[0]) if row else default
    def inside(r):
        return r.get('kickoff') and first<=dayof(r['kickoff'])<=last
    chat=setting('chat_id',0)
    fixtures=set()
    expected=set()
    predicted=set()
    settled=set()
    tracked=set()
    postponed=set()
    results={}
    clashes=set()
    pending=set()
    def finish(k,score):
        if all(type(x) is int and x>=0 for x in score):
            if k in results and results[k]!=score:
                clashes.add(k)
            results[k]=score
    for r in select(journal):
        if not inside(r) or r['created']>=r['kickoff']:
            continue
        k=key(r)
        predicted.add(k)
        outcome=confirmed(journal,r)
        if outcome:
            settled.add(k)
            finish(k,tuple(outcome['score_90']))
    for r in setting('livefootball:fnk_selection',[])+setting('livefootball:soccer365_selection',[]):
        if not inside(r):
            continue
        k=key(r)
        fixtures.add(k)
        if r.get('status') in ('postponed','cancelled'):
            postponed.add(k)
            continue
        if competition_kind(r['competition']) or k[1] in ('epl','seriea','laliga','ligue1','bundesliga'):
            expected.add(k)
        if r.get('status') in ('live','break','finished'):
            tracked.add(k)
        if r.get('status')=='finished':
            finish(k,(r.get('home_score'),r.get('away_score')))
    for p in (journal/'audit_calendar').glob('*.json'):
        if str(first)<=p.stem<=str(last):
            data=json.loads(p.read_text())
            for r in data['fixtures']:
                if inside(r):
                    expected.add(key(r))
            pending.update(data.get('issues',[]))
    expected=(expected|predicted)-postponed
    cards=set()
    videos=set()
    delays=[]
    jobs=Counter()
    kinds=Counter()
    revoked=duplicates=technical=unresolved=stalled=0
    now=time.time()
    since=datetime.combine(first,datetime.min.time(),MOSCOW).timestamp()
    for payload,mid,status,created,expires,checked,reason,detail in db.execute("""
        SELECT p.payload,p.message_id,j.status,p.created,j.expires,d.checked,d.reason,d.detail
        FROM football_goal_posts p LEFT JOIN goal_video_jobs j USING(chat_id,message_id)
        LEFT JOIN goal_video_diagnostics d USING(chat_id,message_id)
        WHERE p.chat_id=? AND p.created>=? AND p.send_state='confirmed'""",(chat,since)):
        p=json.loads(payload)
        r=p['match']
        if not inside(r):
            continue
        k=key(r)
        tracked.add(k)
        if p.get('cancelled'):
            revoked+=1
            continue
        jobs[status or 'no_job']+=1
        if status in ('failed','editing','uncertain') or (reason=='expired' and (detail or '').startswith(('desktop_','network_','telegram_'))):
            technical+=1
        if status=='pending' and expires<now-900:
            stalled+=1
        goals=p.get('goals') or []
        if not goals:
            unresolved+=1
        for g in goals:
            token=k,tuple(g['score'])
            if token in cards:
                duplicates+=1
            cards.add(token)
            kinds[g.get('kind','unknown')]+=1
            if status=='attached' and len(goals)==1:
                videos.add(token)
                if reason=='attached' and checked and checked>=created:
                    delays.append(checked-created)
    albums=Counter()
    for source, in db.execute("""SELECT a.source FROM match_album_trials a JOIN messages m USING(chat_id,message_id)
         WHERE a.chat_id=? AND a.status='attached' AND m.timestamp>=? AND m.timestamp<?""",
         (chat,since,since+((last-first).days+1)*86400)):
        albums[source.split('/')[0]]+=1
    clips=Counter()
    for post, in db.execute('SELECT post FROM goal_video_used WHERE chat_id=? AND created>=? AND created<?',
                            (chat,since,since+((last-first).days+1)*86400)):
        clips['matchpremier' if '/matchpremier/' in post else 'idmanvideo' if '/idmanvideo/' in post else 'other']+=1
    reliable=set(results)-clashes
    count=sum(sum(results[k]) for k in reliable)
    published=sum(1 for k,s in cards if k in reliable and len(s)==2 and all(a<=b for a,b in zip(s,results[k])))
    missing=(fixtures|predicted|tracked)-postponed-reliable
    gaps=[dict(day=k[0],competition=k[1],home=k[2],away=k[3],expected=sum(results[k]),
               cards=sum(t==k for t,s in cards)) for k in sorted(reliable)
          if sum(t==k for t,s in cards)!=sum(results[k])]
    return dict(first=str(first),last=str(last),checked=now,gaps=gaps,found=len(fixtures|predicted|tracked),
        tracked=len(tracked),finished=len(reliable),postponed=len(postponed),without_result=len(missing),
        conflicts=len(clashes),unverified=len(pending) if (journal/'audit_calendar'/f'{last}.json').exists() else None,
        required=len(expected),predicted=len(predicted),missed_predictions=len(expected-predicted),
        settled=len(settled),final_goals=count,published=len(cards),unmatched_final_goals=max(0,count-published),
        duplicates=duplicates,revoked=revoked,unresolved_cards=unresolved,kinds=kinds,jobs=jobs,
        videos=len(videos),without_clip=len(cards-videos),technical=technical,stalled=stalled,
        coverage=round(100*len(videos)/len(cards),1) if cards else None,
        delay_n=len(delays),mean=round(statistics.mean(delays),1) if delays else None,
        median=round(statistics.median(delays),1) if delays else None,
        p95=round(sorted(delays)[ceil(.95*len(delays))-1],1) if delays else None,
        albums=albums,sources=clips,source_absent=None)


def render(r):
    if not r:
        return 'Аудит пока не готов.'
    return ('⚽ Футбольный аудит Бубуса · {last}\n\n'
            'Обнаружено {found}, отслежено {tracked}, завершено {finished}, перенесено {postponed}.\n'
            'Без результата {without_result}, конфликтов {conflicts}, дата не подтверждена {unverified}.\n'
            'Прогнозов требуется {required}, создано {predicted}, пропусков {missed_predictions}, проверено {settled}.\n'
            'Голов по итогам {final_goals}, в карточках {published}, без сопоставления {unmatched_final_goals}, '
            'повторов {duplicates}, отмен {revoked}.\n'
            'Отдельных видео {videos}, без ролика {without_clip}, покрытие {coverage}%, ошибок {technical}, зависло {stalled}.\n'
            'Отсутствие у источника не доказано. Альбомы учитываются отдельно.\n'
            'Источники {services}. Исправлено после сверки {fixed}. Проверить вручную {review}.').format(
                **{k:('н/д' if v is None else v) for k,v in r.items()})


def update(db,checks,client,owner,now):
    day=dayof(now)
    folder=STATE/'audit'
    cal=JOURNAL/'calendar_today.json'
    if cal.is_file():
        data=json.loads(cal.read_text())
        if data.get('day')==str(day) and 0<=now-data['checked']<7200:
            data['issues']=checks.get('Полнота прогнозов',{}).get('issues',[])
            atomic(JOURNAL/'audit_calendar'/f'{day}.json',data)
    if datetime.fromtimestamp(now,MOSCOW).hour<6:
        return
    for delta in (1,2,3):
        target=day-timedelta(days=delta)
        path=folder/f'{target}.json'
        old=json.loads(path.read_text()) if path.exists() else {}
        if old and now-old['checked']<3600:
            continue
        if delta>1 and (not old or not old['review']):
            continue
        r=snapshot(db,target,target)
        r['services']=', '.join(k+' '+checks.get(k,{}).get('status','?') for k in ('ФНК','Sports.ru','Soccer365'))
        r['review']=sum(r[k] or 0 for k in ('without_result','technical','stalled','duplicates','missed_predictions','unverified','unmatched_final_goals'))
        r['fixed']=old.get('fixed',0)+max(0,old.get('review',0)-r['review'])
        atomic(path,r)
        if delta==1:
            atomic(folder/'latest.json',r)
            flag=STATE/'football_audit_owner.enabled'
            marker=folder/f'{target}.attempt'
            if owner and flag.is_file() and not marker.exists() and datetime.fromtimestamp(now,MOSCOW).hour>=10:
                with marker.open('x') as out:
                    out.write(str(now))
                client.send(owner,render(r))
                atomic(folder/f'{target}.sent',dict(checked=now))
