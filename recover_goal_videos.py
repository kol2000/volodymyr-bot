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
from goal_videos import EPL, english_game
from goal_video_media import compact
from attach_match_album import refresh_match
from retained_goal_timeline import restore, TimelineError
from live_football import PREFIX,MOSCOW
from replay_goal_videos import channel_history,jobs_for_posts

WINDOW=7*86400
INTERVAL=300


def active_card_filter(db):
    """Only a cancellation on the football card rules out later recovery."""
    columns={r[1] for r in db.execute('PRAGMA table_info(football_goal_posts)')}
    if not {'chat_id','message_id','match_id','payload'}<=columns:
        return ''
    return """ AND NOT EXISTS (SELECT 1 FROM football_goal_posts p
              WHERE p.chat_id=j.chat_id AND p.message_id=j.message_id AND p.match_id=j.match_id
              AND CASE WHEN json_valid(p.payload) THEN json_extract(p.payload,'$.cancelled')=1 ELSE 1 END) """


def eligible(row, reason, now):
    return (row[6]=='cancelled' and reason in ('expired','waiting','cancelled') and row[4]<=now
            and 0<=now-row[3]<=WINDOW)


def rotating_targets(targets, cursor, limit=30):
    ordered=sorted(targets,key=lambda row:row[1])
    return ([r for r in ordered if r[1]>cursor]+[r for r in ordered if r[1]<=cursor])[:limit]


def attach_confirmed_timeline(match, selection, path, chat, now, *, allow_partial=False):
    from attach_match_album import retained_final

    confirmed = retained_final(
        selection, path=path, now=now, max_age=WINDOW
    )

    if (
        match.id != confirmed.id
        or match.home != confirmed.home
        or match.away != confirmed.away
        or match.kickoff != confirmed.kickoff
        or match.competition != confirmed.competition
        or match.home_score != confirmed.home_score
        or match.away_score != confirmed.away_score
    ):
        raise TimelineError('final_context_changed')

    return restore(confirmed, path, chat, allow_partial=True) if allow_partial else restore(confirmed, path, chat)


def automatic(path=STATE/'bot.sqlite3',config=CONFIG,now=None, *, fetch=fetch_public):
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
                        'ON j.chat_id=d.chat_id AND j.message_id=d.message_id WHERE j.chat_id=? AND j.created>=?'
                        +active_card_filter(db),
                        (chat,now-WINDOW)).fetchall()
        targets=[r[:7] for r in rows if eligible(r[:7],r[7],now)]
        cursor=attach.setting(db,KEY+'catchup_cursor',0)
        english_since=attach.setting(db,KEY+'english_since',float('inf'))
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
    since=datetime.fromtimestamp(min(row[3] for row in batch)-600,MOSCOW).date()
    clips=[]
    def partial(channel, reason):
        print(f'Догон голов: неполная история {channel} ({reason})',flush=True)
    for channel in CHANNELS:
        if channel == EPL and not any(r[3]>=english_since and english_game(selection.get(r[2],{}).get('competition'))
                                      for r in batch):
            continue
        skipped=[]
        try:
            clips.extend(channel_history(channel,since,8,fetch=fetch,skipped=skipped,on_partial=partial))
            if channel != EPL and desktop_ready():
                clips.extend(replace(c,url='desktop-reader:'+c.link) for c,r in skipped if r=='public_media_too_big')
        except Exception as error:
            print('Догон голов: '+channel+' '+type(error).__name__,flush=True)
    clips=list({c.link:c for c in clips if c.link not in used and c.timestamp<=now+120}.values())
    if not clips:return
    latest=max(c.timestamp for c in clips)
    for row in batch:
        if latest < row[3]-600:continue
        if row[2] not in selection or row[1] not in posts:continue
        sel=dict(selection[row[2]])
        if excluded_competition(sel['competition']):continue
        sel['clock']=datetime.fromtimestamp(sel['kickoff'],MOSCOW).strftime('%H:%M')
        try:
            if row[2] not in cache:
                # One attempt per fixture per pass, including unavailable sources.
                cache[row[2]] = None
                refreshed = refresh_match(
                    sel, retained_max_age=WINDOW
                )

                if (
                    refreshed.id.startswith('s365:')
                    and refreshed.status == 'finished'
                    and not refreshed.goals
                    and type(refreshed.home_score) is int
                    and type(refreshed.away_score) is int
                    and refreshed.home_score + refreshed.away_score > 0
                ):
                    refreshed = attach_confirmed_timeline(
                        refreshed, sel, path, chat, now, allow_partial=True
                    )

                    print(
                        f'Догон голов: восстановлена хронология '
                        f'матч={refreshed.id}; '
                        f'голов={len(refreshed.goals)}',
                        flush=True,
                    )

                cache[row[2]] = refreshed
            match=cache[row[2]]
            if match is None:continue
            jobs=jobs_for_posts(match,[(row[1],row[3],posts[row[1]])])
            if len(jobs)!=1:continue
            job=jobs[0];job.update(match_url=match.url)
            plans.append((match,job,sel,posts[row[1]]))
        except (attach.AttachError, TimelineError) as error:
            print(
                f'Догон голов: матч={row[2]}; '
                f'пост={row[1]}; причина={error}',
                flush=True,
            )
        except Exception as error:
            print(
                f'Догон голов: матч={row[2]}; '
                f'ошибка={type(error).__name__}',
                flush=True,
            )
    if not plans:return
    # Fresh target context replaces its stale live-match payload for comparison.
    pool={temporal_identity(j):j for j in peers}
    pool.update({temporal_identity(j):j for _,j,_,_ in plans})
    peers=list(pool.values())
    attached=0
    for match,job,sel,original in plans:
        options=[c for c in clips if c.link not in used and (c.channel != EPL or job['created']>=english_since)
                 and matches_goal(c,job,now)
                 and sum(matches_goal(c,other,now) for other in peers)==1]
        if any(c.channel != EPL for c in options):
            options=[c for c in options if c.channel != EPL]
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
