"""Bounded catch-up of expired, never-uncertain goal jobs in existing posts."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime,timedelta
import json
from pathlib import Path
import sqlite3
import time

import attach_goal_video as attach
from common import STATE,CONFIG
from desktop_reader import ready as desktop_ready,download as desktop_download
from football_policy import excluded_competition
from goal_videos import KEY,CHANNELS,VideoError,fetch_public,matches_goal,temporal_identity
from goal_video_media import compact
from attach_match_album import refresh_match
from live_football import PREFIX,MOSCOW
from replay_goal_videos import channel_history,jobs_for_posts

WINDOW=7*86400
INTERVAL=300


def eligible(row, reason, now):
    return (row[6]=='cancelled' and reason in ('expired','waiting','cancelled') and row[4]<=now
            and 0<=now-row[3]<=WINDOW)


def rotating_targets(targets, cursor, limit=30):
    ordered=sorted(targets,key=lambda row:row[1])
    return ([r for r in ordered if r[1]>cursor]+[r for r in ordered if r[1]<=cursor])[:limit]


def automatic(path=STATE/'bot.sqlite3',config=CONFIG,now=None):
    now=time.time() if now is None else now
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)) as db:
        chat=attach.setting(db,'chat_id')
        if (type(chat) is not int or not attach.setting(db,PREFIX+'enabled',False)
                or not attach.setting(db,KEY+'enabled',True)
                or not attach.setting(db,KEY+'catchup_enabled',False)
                or now<attach.setting(db,'blocked_until',0)
                or now-attach.setting(db,KEY+'catchup_checked',0)<INTERVAL):
            return
        rows=db.execute('SELECT j.*,d.reason FROM goal_video_jobs j LEFT JOIN goal_video_diagnostics d '
                        'ON j.chat_id=d.chat_id AND j.message_id=d.message_id WHERE j.chat_id=? AND j.created>=?',
                        (chat,now-WINDOW)).fetchall()
        targets=[r[:7] for r in rows if eligible(r[:7],r[7],now)]
        cursor=attach.setting(db,KEY+'catchup_cursor',0)
        if not targets:return
        selection={s['id']:s for s in attach.setting(db,PREFIX+'fnk_selection',[])}
        posts={mid:body for mid,body in db.execute('SELECT message_id,COALESCE(body,text) FROM messages '
                                                  'WHERE chat_id=? AND human=0 AND timestamp>=?',(chat,now-WINDOW))}
        used={r[0] for r in db.execute('SELECT post FROM goal_video_used WHERE chat_id=?',(chat,))}
    with attach.database(path) as db:
        db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(KEY+'catchup_checked',json.dumps(now)))
    peers=[json.loads(r[5]) for r in rows]
    plans=[];cache={}
    batch=rotating_targets(targets,cursor)
    # Advance even when old matches have no clips or their source is unavailable.
    with attach.database(path) as db:
        db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(KEY+'catchup_cursor',json.dumps(batch[-1][1])))
    for row in batch:
        if row[2] not in selection or row[1] not in posts:continue
        sel=dict(selection[row[2]])
        if excluded_competition(sel['competition']):continue
        sel['clock']=datetime.fromtimestamp(sel['kickoff'],MOSCOW).strftime('%H:%M')
        try:
            if row[2] not in cache:cache[row[2]]=refresh_match(sel)
            match=cache[row[2]]
            jobs=jobs_for_posts(match,[(row[1],row[3],posts[row[1]])])
            if len(jobs)!=1:continue
            job=jobs[0];job.update(match_url=match.url)
            plans.append((match,job,sel,posts[row[1]]))
        except Exception as error:
            print('Догон голов: источник '+type(error).__name__,flush=True)
    if not plans:return
    since=datetime.fromtimestamp(min(j['created'] for _,j,_,_ in plans),MOSCOW).date()
    clips=[]
    for channel in CHANNELS:
        skipped=[]
        try:
            clips.extend(channel_history(channel,since,8,skipped=skipped))
            if desktop_ready():
                clips.extend(replace(c,url='desktop-reader:'+c.link) for c,r in skipped if r=='public_media_too_big')
        except Exception as error:
            print('Догон голов: '+channel+' '+type(error).__name__,flush=True)
    clips=list({c.link:c for c in clips}.values())
    # Fresh target context replaces its stale live-match payload for comparison.
    pool={temporal_identity(j):j for j in peers}
    pool.update({temporal_identity(j):j for _,j,_,_ in plans})
    peers=list(pool.values())
    attached=0
    for match,job,sel,original in plans:
        options=[c for c in clips if c.link not in used and matches_goal(c,job,now)
                 and sum(matches_goal(c,other,now) for other in peers)==1]
        if len(options)!=1:continue
        clip=options[0]
        try:
            data=compact(desktop_download(clip) if clip.url.startswith('desktop-reader:') else fetch_public(clip.url,video=True))
        except VideoError as error:
            print(f"Догон голов: пост={job['message_id']}; {error}",flush=True)
            continue
        original_fetch=attach.fetch_public
        try:
            attach.fetch_public=lambda url,video=False: data if video and url==clip.url else original_fetch(url,video=video)
            result=attach.run(datetime.fromtimestamp(job['kickoff'],MOSCOW).date(),path,config,
                job['message_id'],f'{clip.channel}/{clip.post_id}',apply=True,
                prepared=(match,job,sel,clip,original),resume_cancelled=True)
        finally:
            attach.fetch_public=original_fetch
        if result==0:attached+=1;used.add(clip.link)
        if attached>=3:break
    print(f'Догон голов: проверено={len(plans)}; добавлено={attached}',flush=True)
