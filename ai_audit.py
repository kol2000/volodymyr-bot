"""Aggregate operational metrics. Never store text, user IDs or generated content."""
import collections
import json
import math
import statistics
import time
from panel_settings import DEFAULTS


def measure(values):
    xs=sorted(v for v in values if isinstance(v,(int,float)) and math.isfinite(v))
    result={'n':len(xs)}
    if xs:
        result.update(mean=round(statistics.mean(xs),3),median=round(statistics.median(xs),3))
        for p in (90,95,99):
            if len(xs)*(100-p)>=100:
                result['p'+str(p)]=round(xs[math.ceil(p*len(xs)/100)-1],3)
    return result


def summarize(rows):
    sent=[m for _,s,m in rows if s=='sent']
    return dict(n=len(rows),sent=len(sent),outcomes=collections.Counter(k+'/'+s for k,s,m in rows),
        timings={key:measure(m.get(key) for m in sent) for key in
            ('total_seconds','queue_seconds','generation_seconds','ttft_seconds','answer_seconds','send_seconds')},
        totals={key:sum(m.get(key,0) for _,_,m in rows) for key in
            ('model_calls','model_switch','fallback_answers','model_timeouts','prompt_tokens','output_tokens')},
        retries=sum(m.get('model_calls',0)>1 for _,_,m in rows))


def report(db,inference,now=None,legacy_window=None):
    now=now or time.time()
    since=now-7*86400
    def setting(key):
        row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        return json.loads(row[0]) if row else DEFAULTS.get(key)
    chat=setting('chat_id')
    groups=collections.defaultdict(list)
    for ts,k,s,raw in db.execute('SELECT created,mode,outcome,metrics FROM quality_runs WHERE chat_id=? AND created BETWEEN ? AND ?',(chat,since,now)):
        m=json.loads(raw)
        version=('%010x'%m['prompt_revision'] if 'prompt_revision' in m else
                 legacy_window[2] if legacy_window and legacy_window[0]<=ts<=legacy_window[1] else 'unknown')
        groups[version].append((k,s,m))
    votes={}
    for version,mid in db.execute('SELECT prompt,message_id FROM quality_versions WHERE chat_id=? AND created BETWEEN ? AND ?',(chat,since,now)):
        cohort=votes.setdefault(version or 'local',collections.Counter())
        cohort['sent']+=1
        counts=list(db.execute('SELECT direction FROM salary_votes WHERE chat_id=? AND message_id=?',(chat,mid)))
        cohort['rated']+=bool(counts)
        for value, in counts:
            cohort['positive' if value>0 else 'negative']+=1
    routes=collections.Counter()
    speed=[]
    for task,route,model,status,raw in inference.execute('SELECT task,route,model,status,metrics FROM inference_events WHERE created BETWEEN ? AND ?',(since,now)):
        routes['/'.join(map(str,(model,route,task,status)))]+=1
        speed.append(json.loads(raw).get('tokens_per_second'))
    return dict(checked=now,groups={k:summarize(v) for k,v in groups.items()},votes=votes,
        inference=dict(routes=routes,speed=measure(speed)),
        settings={k:setting(k) for k in ('virtual_mood','answer_length','dialogue_models','smart_replies','auto_factcheck')})
