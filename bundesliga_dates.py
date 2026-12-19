"""Verify date-only OpenLigaDB revisions against complete DFL matchdays."""
import json
import re
import urllib.request
from datetime import date, datetime
from zoneinfo import ZoneInfo

NAMES = {'SC Freiburg':'Sport-Club Freiburg', 'SV 07 Elversberg':'SV Elversberg'}


def official(round_no):
    url = f'https://www.bundesliga.com/en/bundesliga/matchday/2026-2027/{round_no}'
    with urllib.request.urlopen(url, timeout=12) as response:
        if response.geturl()!=url:
            raise ValueError('Unexpected DFL redirect')
        html=response.read(4_000_000).decode()
    events=[]
    for raw in re.findall(r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',html,re.S):
        data=json.loads(raw)
        for item in data if isinstance(data,list) else [data]:
            if not isinstance(item,dict) or not item.get('startDate'):
                continue
            name=item.get('name','')
            prefix=f'Matchday {round_no}: '
            if not name.startswith(prefix):
                continue
            stamp=datetime.fromisoformat(item['startDate'])
            if stamp.tzinfo is None:
                raise ValueError('Missing DFL timezone')
            events.append([name[len(prefix):].split(',')[0],stamp.astimezone(ZoneInfo('Europe/Berlin')).date().isoformat()])
    return sorted(events)


def verify(old,new,today,fetch=official):
    if dict(old,matches=[])!=dict(new,matches=[]) or len(old['matches'])!=306:
        raise ValueError('Unexpected Bundesliga season')
    rounds=set()
    for a,b in zip(old['matches'],new['matches'],strict=True):
        if a==b:
            continue
        before,after=map(date.fromisoformat,(a['date'],b['date']))
        if (dict(a,date=b['date'])!=b or a['schedule_status']!='TIME_UNCONFIRMED'
                or a['kickoff_utc'] is not None or min(before,after)<=today
                or abs((before-after).days)>3 or not 1<=a['gameweek']<=34):
            raise ValueError('Bundesliga revision requires manual verification')
        rounds.add(a['gameweek'])
    evidence={}
    for week in sorted(rounds):
        expected=sorted([[f"{NAMES.get(r['home'],r['home'])} - {NAMES.get(r['away'],r['away'])}",r['date']]
                         for r in new['matches'] if r['gameweek']==week])
        if len(expected)!=9 or len({x[0] for x in expected})!=9 or expected!=fetch(week):
            raise ValueError(f'DFL mismatch for matchday {week}')
        evidence[str(week)]=expected
    return evidence
