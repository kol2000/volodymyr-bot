"""Join verified albums into existing final-match posts, manually or via --auto."""
import argparse
import hashlib
import json
import re
import subprocess
import shutil
import tempfile
import time
from types import SimpleNamespace
from contextlib import closing
import sqlite3
from datetime import date, datetime
from pathlib import Path

from attach_goal_video import AttachError, check_target, connected_telegram, database
from common import APIError, CONFIG, STATE
from football_policy import excluded_competition
from goal_videos import BASE_CHANNELS as CHANNELS, MAX_VIDEO, fetch_public, media_url, own_post_nodes, norm, ALIASES, VideoError
from kulichki_football import fetch_html, parse_broadcast
from live_football import Document, MOSCOW
from replay_goal_videos import read_history


def album(html, source):
    posts = [n for n in Document(html).root.walk() if n.attrs.get('data-post') == source]
    return _album_from_posts(posts, source)


def _album_from_posts(posts, source):
    channel, number = source.split('/')
    if len(posts) != 1:
        raise AttachError('Альбом не найден однозначно.')
    post = posts[0]
    own = list(own_post_nodes(post))
    captions = {n.text().strip() for n in own if n.has('tgme_widget_message_text')}
    times = {n.attrs['datetime'] for n in own if n.tag == 'time' and n.attrs.get('datetime')}
    if len(captions) != 1 or len(times) != 1 or post.attrs.get('data-protected') in ('1', 'true'):
        raise AttachError('Подпись или время альбома неоднозначны.')
    items = []
    for node in own:
        if not node.has('grouped_media_wrap') or node.tag != 'a':
            continue
        identity = re.fullmatch(r'https://t.me/' + re.escape(channel) + r'/(\d+)\?single', node.attrs.get('href', ''))
        videos = [n.attrs.get('src', '') for n in node.walk() if n.tag == 'video']
        too_big = any(n.has('message_media_not_supported_label') and 'Media is too big' in n.text() for n in node.walk())
        if identity and not videos and too_big:
            items.append((int(identity[1]), 'desktop-reader:https://t.me/'+channel+'/'+identity[1]))
            continue
        if not identity or len(videos) != 1 or not media_url(videos[0]):
            raise AttachError('В альбоме есть неподдерживаемый элемент.')
        items.append((int(identity[1]), videos[0]))
    if not 2 <= len(items) <= 10 or len({i[0] for i in items}) != len(items):
        raise AttachError('Ожидался альбом из 2–10 разных видео.')
    stamp = datetime.fromisoformat(next(iter(times)).replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise AttachError('Нет часового пояса публикации.')
    return next(iter(captions)), stamp.timestamp(), items


def confirm_caption(text, home, away, score):
    # Explicit aliases, not fuzzy matching between unrelated clubs.
    aliases = {'псж': ('псж', 'psg', 'psj'), 'лион': ('лион', 'lyon', 'lion'),
               'гавр': ('havr', 'le havre', 'havre', 'gavr'),
               'монако': ('monako','monaco'),
               'ковентри сити': ('Koventri Siti','Coventry City'),
               'эльферсберг': ('Elvesburq','Elversberg'),
               'боруссия д': ('Borussiya Dortmund','Borussia Dortmund')}
    from football_club_names import aliases as club_aliases
    from goal_channel_names import aliases as channel_aliases
    normalized = norm(text)
    positions = []
    for team in (home, away):
        choices = (team, *aliases.get(team.lower(), ()), *ALIASES.get(team.lower(), ()), *club_aliases(team,norm), *channel_aliases(team))
        if team.lower() == 'париж':
            choices = tuple(a for a in choices if norm(a) == norm(team))
        found = [m.start() for a in choices if (m := re.search(r'(?<!\w)' + re.escape(norm(a)) + r'(?!\w)', normalized))]
        if team.lower()=='париж':
            # Idman labels Paris FC as "Paris 3:1 ...". Never match Paris Saint-Germain.
            m=re.search(r'(?<!\w)paris(?:\s+fc)?\s+(?=\d{1,2}\s*[: ])',normalized)
            if m:found.append(m.start())
        if not found:
            raise AttachError('Команды в подписи не подтверждены.')
        positions.append(min(found))
    if positions[0] >= positions[1]:
        raise AttachError('Порядок команд в альбоме не совпадает.')
    if re.search(r'отмен|аннулир|архив|no goal|disallowed|throwback', text, re.I):
        raise AttachError('Альбом содержит отметку отмены или архива.')
    scores = {(int(a), int(b)) for a, b in re.findall(r'(?<!\d)(\d{1,2})\s*:\s*(\d{1,2})(?!\d)', text)}
    if scores != {tuple(score)}:
        raise AttachError('Итоговый счёт альбома не совпадает с матчем.')


def probe(ffmpeg, path):
    result = subprocess.run([ffmpeg, '-hide_banner', '-i', str(path)], capture_output=True, timeout=20)
    info = result.stderr.decode('utf-8', 'replace')
    duration = re.search(r'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', info)
    if not duration or 'Video:' not in info:
        raise AttachError('Не удалось проверить видео.')
    h, m, s = map(float, duration.groups())
    seconds = 3600*h + 60*m + s
    if not 0 < seconds <= 600:
        raise AttachError('Неподдерживаемая длительность видео.')
    return seconds, 'Audio:' in info


def join_videos(paths, output, ffmpeg):
    if not 2 <= len(paths) <= 10:
        raise AttachError('Неподдерживаемое число роликов.')
    if sum(probe(ffmpeg, p)[0] for p in paths) > 600:
        raise AttachError('Альбом длиннее десяти минут.')
    durations = []
    normalized = []
    for index, path in enumerate(paths):
        duration, sound = probe(ffmpeg, path)
        durations.append(duration)
        target = output.parent / f'part-{index}.mp4'
        args = [ffmpeg, '-nostdin', '-y', '-v', 'error', '-threads', '2', '-i', str(path)]
        if not sound:
            args += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']
        args += ['-map', '0:v:0', '-map', '0:a:0' if sound else '1:a:0',
                 '-vf', 'scale=960:540:force_original_aspect_ratio=decrease,pad=960:540:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25',
                 '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast',
                 '-b:v','900k','-maxrate','1100k','-bufsize','2200k',
                 '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '128k',
                 '-t', str(duration), '-movflags', '+faststart', str(target)]
        result = subprocess.run(args, capture_output=True, timeout=180)
        if result.returncode:
            raise AttachError('Не удалось подготовить один из роликов.')
        normalized.append(target)
    listing = output.parent / 'concat.txt'
    listing.write_text(''.join(f"file '{p.name}'\n" for p in normalized))
    result = subprocess.run([ffmpeg, '-nostdin', '-y', '-v', 'error', '-f', 'concat', '-safe', '1',
                             '-i', str(listing), '-c', 'copy', '-movflags', '+faststart', str(output)],
                            capture_output=True, timeout=60)
    if result.returncode:
        raise AttachError('Склейка не удалась (ffmpeg).')
    if output.stat().st_size > MAX_VIDEO:
        raise AttachError('Склейка превышает лимит размера.')
    actual, sound = probe(ffmpeg, output)
    if abs(actual - sum(durations)) > 0.5 or not sound:
        raise AttachError('Проверка длительности или звука склейки не пройдена.')
    return durations, actual


def archived_sports_url(html, selection):
    """A pair URL may now refer to the return leg. Never guess a game URL."""
    from sports_ssr import extract_match_state
    from sports_source import parse_time
    from soccer365_football import live_identity
    if (selection.get('status') != 'finished'
            or not re.fullmatch(r'sports:\d+', selection.get('id',''))):
        return None
    history = extract_match_state(html).get('football-online-historic-games') or {}
    games = (history.get('versus') or {}).get('list') or []
    rows = [r for r in games if isinstance(r,dict) and 'sports:'+str(r.get('id'))==selection['id']]
    if len(rows) != 1:
        return None
    row = rows[0]
    link = row.get('link') or ''
    if (not re.fullmatch(r'/football/match/\d+/',link)
            or parse_time(row.get('scheduledAt')) != selection['kickoff']
            or (row.get('tournament') or {}).get('name') != selection['competition']):
        return None
    for side in ('home','away'):
        team = row.get(side) or {}
        if (live_identity(team.get('name','')) != live_identity(selection[side])
                or type(team.get('score')) is not int or team['score'] != selection.get(side+'_score')):
            return None
    return 'https://www.sports.ru'+link


def refresh_match(selection, *, retained_max_age=6*3600, allow_archive=False):
    if selection.get("source") == "Sports.ru" or selection.get("id", "").startswith("sports:"):
        from soccer365_football import live_identity
        from sports_shadow import fetch_match
        from sports_source import parse_match
        from sports_calendar import valid_url as sports_url
        from dataclasses import replace
        if not sports_url(selection['url']):
            raise AttachError("Некорректная ссылка Sports.ru")
        url = selection['url']
        html = fetch_match(url)
        match = parse_match(html)
        if allow_archive and selection.get('id','').startswith('sports:') and selection['id'] != match.id:
            historical = archived_sports_url(html,selection)
            if historical and historical != url:
                url = historical
                match = parse_match(fetch_match(url))
                if (match.status != 'finished' or match.competition != selection['competition'] or
                        (match.home_score,match.away_score) != (selection['home_score'],selection['away_score'])):
                    raise AttachError('Итог архивного матча Sports.ru изменился.')
        if (match.url != url or match.kickoff != selection['kickoff']
                or not selection.get('id')
                or live_identity(match.home) != live_identity(selection['home'])
                or live_identity(match.away) != live_identity(selection['away'])
                or (selection['id'].startswith('sports:') and selection['id'] != match.id)):
            raise AttachError("Идентификаторы матча Sports.ru не совпадают")
        return replace(match, id=selection['id'], competition=selection['competition'])
    from soccer365_football import valid_url, fetch, broadcast
    from live_football import FootballError
    if selection.get('source') == 'Soccer365' or selection.get('id','').startswith('s365:'):
        if not valid_url(selection['url']):
            raise AttachError('Некорректный источник Soccer365.')
        try:return broadcast(fetch(selection['url']), selection)
        except FootballError as error:
            if not str(error).startswith(('soccer365_unavailable','soccer365_http_','soccer365_captcha_required','soccer365_retry_after')):raise
            return retained_final(selection, max_age=retained_max_age)
    return parse_broadcast(fetch_html(selection['url']), selection)


def retained_final(selection, path=None, now=None, *, max_age=6*3600):
    """Use an already published final, never infer completion from an old live score."""
    from live_football import Match
    from dataclasses import fields
    now=time.time() if now is None else now
    path=STATE/'bot.sqlite3' if path is None else path
    day=datetime.fromtimestamp(selection['kickoff'],MOSCOW).date()
    selected,posts,_=read_history(path,day)
    rows=[r for r in selected if r['id']==selection['id']]
    if len(rows)!=1:raise AttachError('Нет единственного сохранённого финала.')
    row=rows[0]
    if any(row.get(k)!=selection.get(k) for k in ('home','away','kickoff','home_score','away_score')):
        raise AttachError('Сохранённый итог изменился.')
    if (row.get('status')!='finished' or not 0<=now-row.get('checked',0)<=max_age
            or any(type(row.get(k)) is not int for k in ('home_score','away_score'))):
        raise AttachError('Нет свежего подтверждённого финала.')
    header=f"{row['home']} — {row['away']} · {row['home_score']}:{row['away_score']}"
    if not any(final_card(body) and header in body and row['kickoff']+75*60<=stamp<=now
               and 0<=now-stamp<=max_age for _,stamp,body in posts):
        raise AttachError('Нет опубликованного подтверждения финала.')
    print('Источник временно недоступен: использован сохранённый и опубликованный финал '+row['id'],flush=True)
    return Match(**{f.name:row[f.name] for f in fields(Match) if f.name in row})


def final_card(body):
    return '🏁 Матч завершён' in body.split('\n',1)[0]


def unique_selections(selected):
    # The same fixture may be retained by both providers. Prefer FNK when both agree.
    result={}
    for row in sorted(selected,key=lambda s:s.get('id','').startswith('s365:')):
        key=(row['home'],row['away'],row['kickoff'])
        result.setdefault(key,row)
    return list(result.values())


def album_final(selection):
    """A final montage needs the verified final score, never a reconstructed timeline."""
    from live_football import FootballError
    try:
        return refresh_match(selection)
    except FootballError as error:
        if (str(error)!='sports_inconsistent_score_timeline'
                or not selection.get('id','').startswith('sports:')
                or selection.get('status')!='finished'):
            raise
        from espn_finals import final
        match=final(dict(selection,match_id=selection['id'],kind='european_league'))
        if (match.status!='finished' or match.kickoff!=selection['kickoff']
                or (match.home_score,match.away_score)!=(selection['home_score'],selection['away_score'])):
            raise AttachError('ESPN не подтвердил сохранённый итог матча.')
        return match


def run(args):
    if not re.fullmatch(r'(?:'+'|'.join(CHANNELS)+r')/[1-9]\d{0,11}', args.source):
        raise AttachError('Некорректный источник.')
    selected, posts, _ = read_history(STATE / 'bot.sqlite3', date.fromisoformat(args.date), include_sports=True)
    targets = [p for p in posts if p[0] == args.message_id and final_card(p[2])]
    if len(targets) != 1:
        raise AttachError('Итоговый пост не найден.')
    _, created, original = targets[0]
    matches = [s for s in unique_selections(selected) if f"{s['home']} — {s['away']}" in original]
    if len(matches) != 1:
        raise AttachError('Матч не определён однозначно.')
    selection = dict(matches[0])
    selection['clock'] = datetime.fromtimestamp(selection['kickoff'], MOSCOW).strftime('%H:%M')
    match = album_final(selection)
    if match.status != 'finished' or excluded_competition(match.competition):
        raise AttachError('Матч не завершён или турнир исключён.')
    score = (match.home_score, match.away_score)
    if f'{match.home} — {match.away} · {score[0]}:{score[1]}' not in original:
        raise AttachError('Итог матча не совпадает с постом.')
    channel, number = args.source.split('/')
    text, stamp, items = album(fetch_public(f'https://t.me/s/{channel}?before={int(number)+1}'), args.source)
    confirm_caption(text, match.home, match.away, score)
    if not match.kickoff <= stamp <= created + 6*3600:
        raise AttachError('Альбом вне времени этого матча.')
    # Request verified Desktop downloads only after match identity is confirmed.
    from desktop_reader import download as desktop_download
    from goal_videos import Clip
    pending = []
    for post_id, url in items:
        if url.startswith('desktop-reader:'):
            try:
                desktop_download(Clip(channel,post_id,stamp,text,url))
            except VideoError as error:
                pending.append(str(error))
    if pending:
        raise AttachError('Ожидание загрузчика альбома: '+', '.join(pending))
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    # Temporary media are removed after success or failure, including automatic runs.
    with tempfile.TemporaryDirectory(prefix='album-', dir=STATE) as directory:
        render_and_attach(args, match, selection, score, items, original, Path(directory), ffmpeg)
    if args.apply:
        from desktop_reader import archive_attached_album
        from attach_goal_video import setting
        try:
            with closing(sqlite3.connect((STATE/'bot.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)) as db:
                archived=archive_attached_album(db,setting(db,'chat_id'),args.message_id,args.source,text,items)
            if archived:
                print(f'Закрыто резервных заявок Desktop: {len(archived)}',flush=True)
        except (OSError,sqlite3.Error,ValueError):
            print('Альбом прикреплён, сверка очереди Desktop не завершена.',flush=True)


def download_album_clip(url, source):
    if url.startswith('desktop-reader:'):
        from desktop_reader import download
        from goal_videos import Clip
        channel,post = source.split('/')
        try:
            return download(Clip(channel,int(post),0,'',url))
        except VideoError as error:
            raise AttachError('Загрузчик альбома: '+str(error)) from None
    for attempt in range(2):
        try:
            return fetch_public(url, video=True)
        except VideoError as error:
            reason = str(error)
            if attempt == 0 and reason in ('network_error', 'download_timeout', 'http_502', 'http_503', 'http_504'):
                print(f'Ролик {source}: {reason}; повтор скачивания', flush=True)
                continue
            raise AttachError(f'Ролик {source}: {reason}') from None


def check_album_target(db, message_id, original):
    from attach_goal_video import setting
    chat=setting(db,'chat_id')
    row=db.execute('SELECT status FROM goal_video_jobs WHERE chat_id=? AND message_id=?',(chat,message_id)).fetchone()
    expected=row[0] if row and row[0] in ('pending','cancelled') and final_card(original) else None
    return check_target(db,message_id,original,expected_status=expected)


def render_and_attach(args, match, selection, score, items, original, output_dir, ffmpeg):
    channel = args.source.split('/')[0]
    caption = original + '\n\nВидео голов: https://t.me/' + args.source
    if len(caption.encode('utf-16-le'))//2 > 1024:
        raise AttachError('Итоговая подпись слишком длинная.')
    if args.apply:
        with database(STATE / 'bot.sqlite3') as db:
            chat = check_album_target(db, args.message_id, original)
            ensure_journal(db)
            if was_attempted(db, chat, args.message_id, args.source):
                raise AttachError('Этот альбом уже отправлялся; автоматического повтора нет.')
    paths, hashes = [], set()
    for index, (post_id, url) in enumerate(items):
        path = output_dir / f'source-{index}.mp4'
        data = download_album_clip(url, f'{channel}/{post_id}')
        digest = hashlib.sha256(data).hexdigest()
        if digest in hashes and getattr(args,'unique_clips',False):
            continue
        if digest in hashes:
            raise DuplicateClip('В альбоме повторяется один и тот же ролик.')
        hashes.add(digest)
        path.write_bytes(data)
        paths.append(path)
        print(f'Получен ролик {channel}/{post_id}', flush=True)
    if getattr(args,'unique_clips',None) and len(paths)!=args.unique_clips:
        raise AttachError('Число уникальных роликов изменилось.')
    if len(paths)!=len(items):
        if len(paths)<2 or len(items)!=sum(score):
            raise AttachError('Нельзя подтвердить состав неполной нарезки.')
        noun='ролика' if len(paths)<5 else 'роликов'
        caption=original+f'\n\nНеполная нарезка · {len(paths)} {noun}\nhttps://t.me/'+args.source
        if len(caption.encode('utf-16-le'))//2 > 1024:
            raise AttachError('Итоговая подпись слишком длинная.')
    output = output_dir / 'joined.mp4'
    durations, actual = join_videos(paths, output, ffmpeg)
    print(f'Склейка проверена: {durations} -> {actual:.2f} сек., {output.stat().st_size/1048576:.2f} МБ', flush=True)
    if not args.apply:
        return
    fresh = album_final(selection)
    if fresh.status != 'finished' or (fresh.home_score, fresh.away_score) != score:
        raise AttachError('Итог матча изменился.')
    telegram = connected_telegram(CONFIG)
    path = STATE / 'bot.sqlite3'
    data = output.read_bytes()
    with database(path) as db:
        chat = check_album_target(db, args.message_id, original)
        ensure_journal(db)
        if was_attempted(db, chat, args.message_id, args.source):
            raise AttachError('Этот альбом уже отправлялся; автоматического повтора нет.')
        db.execute("UPDATE goal_video_jobs SET status='album_editing' WHERE chat_id=? AND message_id=? AND status IN ('pending','cancelled')",(chat,args.message_id))
        db.execute('INSERT INTO match_album_trials VALUES (?,?,?,?,?)', (chat,args.message_id,args.source,hashlib.sha256(data).hexdigest(),'editing'))
    try:
        result = telegram.edit_video(chat, args.message_id, data, caption)
        if not (isinstance(result,dict) and result.get('message_id') == args.message_id and result.get('chat',{}).get('id') == chat and result.get('video',{}).get('file_id')):
            raise AttachError('Telegram не подтвердил целевой пост.')
    except Exception as error:
        with database(path) as db:
            db.execute("UPDATE goal_video_jobs SET status='album_uncertain' WHERE chat_id=? AND message_id=? AND status='album_editing'",(chat,args.message_id))
            db.execute('UPDATE match_album_trials SET status=? WHERE chat_id=? AND message_id=?', ('uncertain',chat,args.message_id))
            if isinstance(error, APIError) and error.retry_after:
                db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',
                           ('blocked_until',json.dumps(time.time()+error.retry_after)))
        raise AttachError('Результат редактирования не подтверждён; повтор запрещён до ручной проверки.') from None
    with database(path) as db:
        db.execute("UPDATE goal_video_jobs SET status='album_attached' WHERE chat_id=? AND message_id=? AND status='album_editing'",(chat,args.message_id))
        db.execute('UPDATE match_album_trials SET status=? WHERE chat_id=? AND message_id=?', ('attached',chat,args.message_id))
        db.execute('UPDATE messages SET text=?,body=? WHERE chat_id=? AND message_id=?', (caption[:1000],caption,chat,args.message_id))
    print(f'УСПЕХ: видео в существующем итоговом посте №{args.message_id}; новых сообщений нет.', flush=True)


def ensure_journal(db):
    db.execute('CREATE TABLE IF NOT EXISTS match_album_trials (chat_id INTEGER, message_id INTEGER, source TEXT, digest TEXT, status TEXT, PRIMARY KEY(chat_id,message_id), UNIQUE(chat_id,source))')


def was_attempted(db, chat, message_id, source):
    # Even an interrupted editing/uncertain attempt must never be repeated blindly.
    return bool(db.execute('SELECT 1 FROM match_album_trials WHERE chat_id=? AND (message_id=? OR source=?)',
                           (chat, message_id, source)).fetchone())


def run_scan(albums, singles, fetch=fetch_public, clock=time.monotonic):
    """Share successful preview reads only within one short worker pass."""
    from functools import lru_cache
    started = clock()
    preview = lru_cache(maxsize=16)(fetch)
    try:
        albums(fetch=preview)
        if clock() - started >= 90:
            preview.cache_clear()
        singles(fetch=preview)
    finally:
        preview.cache_clear()


def album_history(fetch=fetch_public, pages=4):
    result = {}
    for channel in CHANNELS:
        cursor = None
        for _ in range(pages):
            try:
                html = fetch('https://t.me/s/' + channel + (f'?before={cursor}' if cursor else ''))
                index = {}
                for node in Document(html).root.walk():
                    source = node.attrs.get('data-post', '')
                    if re.fullmatch(re.escape(channel)+r'/\d+', source):
                        index.setdefault(source, []).append(node)
                for source, posts in index.items():
                    try:
                        text, stamp, items = _album_from_posts(posts, source)
                        result[source] = dict(source=source, text=text, stamp=stamp,
                                              children=[i[0] for i in items])
                    except (AttachError, ValueError):
                        continue
                numbers = [int(i.split('/')[1]) for i in index]
                if not numbers or (cursor is not None and min(numbers) >= cursor):
                    break
                cursor = min(numbers)
            except Exception as error:
                print(f'Альбомы {channel}: {type(error).__name__}', flush=True)
                break
    return list(result.values())


def candidates(selected, posts, albums, now):
    result = []
    selections = list(unique_selections(selected))
    posts = [(mid, created, body) for mid, created, body in posts
             if final_card(body) and 0 <= now-created <= 7*86400]
    for entry in albums:
        found = []
        for message_id, created, original in posts:
            for selection in selections:
                if selection.get('status') != 'finished' or excluded_competition(selection['competition']):
                    continue
                score = (selection.get('home_score'), selection.get('away_score'))
                if None in score or sum(score) == 0:
                    continue
                header = f"{selection['home']} — {selection['away']} · {score[0]}:{score[1]}"
                if header not in original or not selection['kickoff'] <= created <= selection['kickoff']+6*3600:
                    continue
                if not selection['kickoff'] <= entry['stamp'] <= min(now+120, created+6*3600):
                    continue
                try:
                    confirm_caption(entry['text'], selection['home'], selection['away'], score)
                except AttachError as error:
                    # A final-score candidate must not disappear silently: this is
                    # useful when the source introduces a new spelling of a team.
                    if re.search(r'(?<!\d)' + str(score[0]) + r'\s*:\s*' + str(score[1]) + r'(?!\d)', entry['text']):
                        print(f"Альбом {entry['source']} → пост {message_id}: {error}", flush=True)
                    continue
                found.append(dict(date=datetime.fromtimestamp(selection['kickoff'], MOSCOW).date().isoformat(),
                                  message_id=message_id, source=entry['source'], apply=True))
        if len(found) == 1:
            result.append(found[0])
    # Multiple plausible albums for one final card also require manual review.
    return [r for r in result if sum(x['message_id'] == r['message_id'] for x in result) == 1]


class DuplicateClip(AttachError):
    pass


def automatic(path=STATE / 'bot.sqlite3', fetch=fetch_public, execute=run, now=None):
    from attach_goal_video import setting
    from goal_videos import KEY
    from live_football import PREFIX
    now = time.time() if now is None else now
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)) as db:
        chat = setting(db, 'chat_id')
        if (type(chat) is not int or not setting(db, PREFIX+'enabled', False)
                or not setting(db, KEY+'enabled', True) or now < setting(db, 'blocked_until', 0)):
            return
        selected = setting(db, PREFIX+'fnk_selection', [])
        posts = db.execute('SELECT message_id,timestamp,COALESCE(body,text) FROM messages WHERE chat_id=? AND human=0 AND timestamp>=?',
                           (chat,now-7*86400)).fetchall()
    if not any(final_card(p[2]) for p in posts):
        return
    options = candidates(selected, posts, album_history(fetch,pages=8), now)
    # Operator exclusions are local to the deployment and survive worker restarts.
    skip_file = Path(path).parent / 'album_exclusions.txt'
    excluded = set(skip_file.read_text(encoding='utf-8').split()) if skip_file.exists() else set()
    for option in options:
        if option['source'] in excluded:
            continue
        with database(path) as db:
            ensure_journal(db)
            db.execute('CREATE TABLE IF NOT EXISTS match_album_checks (chat_id INTEGER, message_id INTEGER, source TEXT, retry_at REAL, error TEXT, PRIMARY KEY(chat_id,message_id,source))')
            if was_attempted(db, chat, option['message_id'], option['source']):
                continue
            previous = db.execute('SELECT retry_at FROM match_album_checks WHERE chat_id=? AND message_id=? AND source=?',
                                  (chat,option['message_id'],option['source'])).fetchone()
            if previous and now < previous[0]:
                continue
            db.execute('INSERT OR REPLACE INTO match_album_checks VALUES (?,?,?,?,?)',
                       (chat,option['message_id'],option['source'],now+300,'preparing'))
        try:
            execute(SimpleNamespace(**option))
            with database(path) as db:
                db.execute("""DELETE FROM match_album_checks WHERE chat_id=? AND message_id=? AND source=?
                           AND EXISTS (SELECT 1 FROM match_album_trials t WHERE t.chat_id=match_album_checks.chat_id
                           AND t.message_id=match_album_checks.message_id AND t.source=match_album_checks.source
                           AND t.status='attached')""",(chat,option['message_id'],option['source']))
        except Exception as error:
            with database(path) as db:
                code=type(error).__name__
                if str(error)=='sports_inconsistent_score_timeline':
                    code='sports_inconsistent_score_timeline'
                delay=3600 if isinstance(error,DuplicateClip) else 300
                db.execute('UPDATE match_album_checks SET error=?,retry_at=? WHERE chat_id=? AND message_id=? AND source=?',
                           (code,now+delay,chat,option['message_id'],option['source']))
            reason = str(error) if isinstance(error, AttachError) else type(error).__name__
            print(f"Альбом {option['source']}: {reason}", flush=True)
        # One album per pass: bound resource use and re-read settings before the next.
        break


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--auto', action='store_true')
    parser.add_argument('--date')
    parser.add_argument('--message-id', type=int)
    parser.add_argument('--source')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--unique-clips', type=int,choices=range(2,10),help='Только вручную, ожидаемое количество роликов после удаления дублей')
    try:
        args = parser.parse_args()
        if args.auto and args.unique_clips:
            parser.error('Неполная нарезка доступна только вручную.')
        # Linux VM: serialize manual and automatic runs before downloading or editing.
        import fcntl
        with (STATE / 'match-albums.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.auto:
                from recover_goal_videos import automatic as recover_goals
                run_scan(automatic, recover_goals)
            elif args.date and args.message_id and args.source:
                run(args)
            else:
                parser.error('Нужны --auto либо --date, --message-id и --source.')
    except Exception as error:
        print(str(error) if isinstance(error, AttachError) else 'Ошибка: ' + type(error).__name__)
        raise SystemExit(1)

