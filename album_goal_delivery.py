"""Link album children to existing posts. Activation is local and prospective."""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

import attach_goal_video as attach
from album_goal_matcher import match_album
from attach_match_album import album, confirm_caption, download_album_clip, refresh_match
from common import CONFIG
from goal_video_media import compact
from goal_videos import Clip, KEY, fetch_public, minute_values
from live_football import PREFIX, MOSCOW
from recover_goal_videos import attach_confirmed_timeline, WINDOW
from replay_goal_videos import jobs_for_posts

# Broadcast graphics, not club aliases or forecast identities.
CODES = {
    'интер':'INT', 'торино':'TOR', 'вердер':'SVW', 'байер':'B04 BO4',
    'лион':'OL', 'марсель':'OM', 'ювентус':'JUV', 'монца':'MON',
    'халл':'HUL', 'тоттенхэм':'TOT', 'тоттенхэм хотспур':'TOT',
    'псж':'PSG', 'мамелоди сандаунз':'SUN', 'црвена звезда':'ZVE',
    'трабзонспор':'TRA', 'аякс':'AJX', 'хетафе':'GET', 'бавария':'BAY FCB',
    'бавария мюнхен':'BAY FCB', 'лечче':'LEC', 'севилья':'SEV',
    'расинг':'RAC', 'милан':'MIL', 'комо':'COM', 'лейпциг':'RBL',
    'боруссия д':'BVB BBV', 'боруссия дортмунд':'BVB BBV', 'аугсбург':'FCA',
    'леверкузен':'B04', 'псв':'PSV', 'атлетико':'ATM', 'ланс':'LEN',
    'будё-глимт':'BOD', 'брайтон':'BHA', 'монако':'MON', 'ливерпуль':'LIV',
    'порту':'POR', 'фулхэм':'FUL', 'брентфорд':'BRE', 'ньюкасл':'NEW',
    'ипсвич':'IPS', 'манчестер юнайтед':'MUN', 'манчестер сити':'MCI',
    'челси':'CHE', 'арсенал':'ARS', 'астон вилла':'AVL', 'эвертон':'EVE',
    'лидс':'LEE', 'борнмут':'BOU', 'вест хэм':'WHU', 'кристал пэлас':'CRY',
    'ноттингем форест':'NFO', 'вулверхэмптон':'WOL', 'саутгемптон':'SOU',
    'реал мадрид':'RMA', 'барселона':'BAR', 'вильярреал':'VIL',
    'валенсия':'VAL', 'бетис':'BET', 'реал сосьедад':'RSO', 'атлетик':'ATH',
    'малага':'MAL', 'осасуна':'OSA', 'сельта':'CEL', 'алавес':'ALA',
    'леванте':'LEV', 'жирона':'GIR', 'райо вальекано':'RAY',
    'лацио':'LAZ', 'наполи':'NAP', 'рома':'ROM', 'аталанта':'ATA',
    'болонья':'BOL', 'фрозиноне':'FRO', 'фиорентина':'FIO', 'пиза':'PIS',
    'удинезе':'UDI', 'дженоа':'GEN', 'кальяри':'CAG', 'парма':'PAR',
    'сассуоло':'SAS', 'венеция':'VEN', 'штутгарт':'VFB', 'айнтрахт ф':'SGE',
    'фрайбург':'SCF', 'майнц':'M05', 'вольфсбург':'WOB', 'боруссия м':'BMG',
    'хоффенхайм':'TSG', 'гамбург':'HSV', 'кельн':'KOE', 'кёльн':'KOE',
    'лилль':'LOSC LIL', 'ренн':'REN', 'ницца':'NIC', 'тулуза':'TFC TOU',
    'галатасарай':'GS GAL', 'бенфика':'BEN SLB', 'спортинг':'SCP',
}


def excluded(path, source):
    file = path.parent / 'album_exclusions.txt'
    return file.exists() and source in file.read_text(encoding='utf-8').split()


def enabled_since(path):
    try:
        start = int((path.parent / 'album_goals_since').read_text().strip())
        return start if start > 0 else None
    except (OSError, ValueError):
        return None


def team_codes(candidate):
    return [CODES.get(candidate[k].casefold().strip(), '').split() for k in ('home','away')]


def recognize(candidate, report):
    goals = candidate['goals']
    clips = report['clips']
    if (candidate['source'] != report['source'] or len(clips) != len(goals)
            or len({c['post_id'] for c in clips}) != len(clips)
            or any(c.get('error') or not re.fullmatch('[a-f0-9]{64}', c.get('sha256') or '')
                   for c in clips)
            or len({c['sha256'] for c in clips}) != len(clips)):
        raise ValueError('incomplete_or_duplicate')
    confirm_caption(report['caption'], candidate['home'], candidate['away'], tuple(candidate['final_score']))
    codes = team_codes(candidate)
    if not all(codes) or set(codes[0]) & set(codes[1]):
        raise ValueError('unknown_codes')
    return match_album(report, dict(goals=goals, home_codes=codes[0], away_codes=codes[1]))


def verify_target(db, path, candidate, chat, mid):
    start = enabled_since(path)
    if (not start or candidate['kickoff'] < start or excluded(path, candidate['source'])
            or not attach.setting(db, KEY+'catchup_enabled', False)):
        raise attach.AttachError('album_disabled')
    row = db.execute("""
        SELECT j.created,j.payload,COALESCE(m.body,m.text)
        FROM goal_video_jobs j JOIN messages m USING(chat_id,message_id)
        JOIN football_goal_posts p USING(chat_id,message_id,match_id)
        JOIN goal_video_diagnostics d USING(chat_id,message_id)
        JOIN match_album_trials a ON a.chat_id=j.chat_id
        WHERE j.chat_id=? AND j.message_id=? AND j.match_id=? AND m.human=0
          AND j.status='cancelled' AND j.expires<=? AND j.created>=? AND m.timestamp>=?
          AND d.reason IN ('expired','waiting')
          AND p.send_state='confirmed' AND p.edit_state='idle'
          AND coalesce(json_extract(p.payload,'$.cancelled'),0)=0
          AND a.source=? AND a.message_id=? AND a.status='attached'
    """, (chat,mid,candidate['match_id'],time.time(),start,start,
          candidate['source'],candidate['final_message_id'])).fetchone()
    if not row:
        raise attach.AttachError('album_target_changed')
    return row


def deliver(path, candidate, report, items):
    source = candidate['source']
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        chat = attach.setting(db, 'chat_id')
        selected = [s for s in attach.setting(db, PREFIX+'fnk_selection', [])
                    if s['id'] == candidate['match_id']]
        if len(selected) != 1:
            raise ValueError('selection_changed')
        rows = {i['message_id']: verify_target(db,path,candidate,chat,i['message_id']) for i in items}
    sel = dict(selected[0])
    sel['clock'] = datetime.fromtimestamp(sel['kickoff'], MOSCOW).strftime('%H:%M')
    match = refresh_match(sel, retained_max_age=WINDOW, allow_archive=True)
    if (match.id != candidate['match_id'] or match.status != 'finished'
            or match.kickoff != candidate['kickoff']
            or (match.home, match.away) != (candidate['home'],candidate['away'])
            or [match.home_score,match.away_score] != candidate['final_score']):
        raise ValueError('fixture_changed')
    if match.id.startswith('sports:'):
        sel['url'] = match.url
    if not match.goals:
        match = attach_confirmed_timeline(match, sel, path, chat, time.time())
    if len(match.goals) != len(candidate['goals']):
        raise ValueError('incomplete_timeline')
    for goal in candidate['goals']:
        hits = [g for g in match.goals if list(g.score)==goal['after']]
        if (len(hits) != 1 or minute_values(hits[0].minute) != {goal['minute']}
                or hits[0].player != goal['player']):
            raise ValueError('timeline_changed')
    channel, number = source.split('/')
    text, stamp, children = album(fetch_public(f'https://t.me/s/{channel}?before={int(number)+1}'), source)
    urls = dict(children)
    if (text.strip() != report['caption'].strip() or stamp != report['timestamp']
            or not match.kickoff <= stamp <= match.kickoff + 12*3600
            or set(urls) != {c['post_id'] for c in report['clips']}):
        raise ValueError('album_changed')

    def guard(db, current_chat, mid):
        if current_chat != chat:
            raise attach.AttachError('chat_changed')
        verify_target(db, path, candidate, chat, mid)

    for item in items:
        mid, child = item['message_id'], item['post_id']
        created, raw, original = rows[mid]
        jobs = jobs_for_posts(match, [(mid,created,original)])
        if len(jobs) != 1:
            continue
        job = jobs[0]
        job['match_url'] = match.url
        goal, prior = job['goal'], json.loads(raw)['goal']
        if (list(goal['score']) != item['score_after'] or list(prior['score']) != item['score_after']
                or any(goal[k] != prior[k] for k in ('minute','player','kind'))
                or goal['player'] != item['player'] or minute_values(goal['minute']) != {item['minute']}):
            continue
        clip = Clip(channel,child,stamp,text,urls[child])
        data = download_album_clip(clip.url, f'{channel}/{child}')
        if hashlib.sha256(data).hexdigest() != item['sha256']:
            raise ValueError('clip_changed')
        if attach.run(datetime.fromtimestamp(match.kickoff,MOSCOW).date(), path, CONFIG,
                      mid, f'{channel}/{child}', apply=True, resume_cancelled=True,
                      prepared=(match,job,sel,clip,original), video_data=compact(data),
                      reservation_guard=guard):
            raise RuntimeError('edit_not_confirmed')


def process_reports(candidates, root, path):
    start = enabled_since(path)
    attempted = False
    for candidate in candidates:
        folder = root / candidate['source'].split('/')[1]
        report_path = folder / 'report_enriched.json'
        if not report_path.exists():
            continue
        summary = folder / 'goal_matches.json'
        try:
            report = json.loads(report_path.read_text())
            results = recognize(candidate, report)
            missing = {g['message_id'] for g in candidate['goals'] if g['eligible']}
            ready = [i for i in results if i['status']=='SCOREBOARD_MATCH' and i['message_id'] in missing]
            output = dict(source=candidate['source'], results=results, ready=len(ready))
        except Exception as error:
            ready = []
            output = dict(source=candidate['source'], error=str(error) if type(error) is ValueError
                          and str(error) in ('unknown_codes','incomplete_or_duplicate') else type(error).__name__)
        serialized = json.dumps(output,ensure_ascii=False,indent=2)
        if not summary.exists() or summary.read_text() != serialized:
            temp = summary.with_suffix('.tmp')
            temp.write_text(serialized)
            temp.replace(summary)
        if not ready or attempted or not start or candidate['kickoff'] < start:
            continue
        retry = folder / 'delivery_retry'
        if retry.exists() and retry.stat().st_mtime > time.time()-3600:
            continue
        attempted = True
        retry.touch()
        try:
            deliver(path,candidate,report,ready[:2])
            retry.unlink(missing_ok=True)
        except Exception as error:
            print('Album delivery deferred',candidate['source'],type(error).__name__,flush=True)
