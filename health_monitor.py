"""Bubus diagnostics. Read-only by default; --write enables snapshots/backups/alerts."""
import argparse
from datetime import datetime
import hashlib,io,json,os,shutil,sqlite3,subprocess,tarfile,tempfile,time
from pathlib import Path

from common import ROOT,STATE,Telegram,load_config,http_json
from live_football import MOSCOW
from health_metrics import atomic

HEALTH=STATE/'health'
BACKUPS=STATE/'health_backups'
TIMERS=('bubus-forecast-cycle.timer','bubus-forecast-weekly.timer','bubus-forecast-daily.timer','bubus-forecast-bingo.timer','bubus-expansion-refresh.timer')


def result(status,detail):return dict(status=status,detail=detail,checked=time.time())


def command(*args):
    r=subprocess.run(args,capture_output=True,text=True,timeout=15)
    return r.stdout.strip()


def unit(name):return command('systemctl','is-active',name)


def read(path,default=None):
    try:return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError,ValueError):return default or {}


def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def db():return sqlite3.connect((STATE/'bot.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=10)


def server():
    free=shutil.disk_usage(ROOT)
    mem={line.split(':')[0]:int(line.split()[1])*1024 for line in Path('/proc/meminfo').read_text().splitlines()}
    available=mem['MemAvailable']/mem['MemTotal'];load=os.getloadavg()[1]/(os.cpu_count() or 1)
    status='error' if free.free<1024**3 or available<.05 else 'warn' if free.free/free.total<.1 or available<.1 or load>1.5 else 'ok'
    return result(status,f'Диск свободно {free.free/1024**3:.1f} ГБ; RAM {available:.0%} свободно; load5/CPU {load:.2f}')


def sqlite_check():
    with db() as conn:
        conn.execute('PRAGMA busy_timeout=10000')
        values=conn.execute('PRAGMA quick_check').fetchall()
    return result('ok' if values==[('ok',)] else 'error','quick_check: OK' if values==[('ok',)] else 'Нарушена целостность SQLite; автоматическое восстановление запрещено')


def desktop():
    from desktop_reader import OUTPUT,REQUESTS
    beat=read(OUTPUT/'heartbeat.json');age=time.time()-beat.get('checked',0)
    states=[unit(n) for n in ('bubus-telegram-desktop','bubus-desktop-worker','bubus-desktop-export')]
    good=all(x=='active' for x in states) and 0<=age<600 and os.access(REQUESTS,os.R_OK | os.X_OK)
    stalled=0
    for request in REQUESTS.glob('*.json'):
        if not 1800<time.time()-request.stat().st_mtime<7*86400:continue
        if not ((OUTPUT/(request.stem+'.json')).exists() and (OUTPUT/(request.stem+'.mp4')).exists()):stalled+=1
    return result('error' if not good else 'warn' if stalled else 'ok',f'Службы {"/".join(states)}; heartbeat {int(age)} с; запросов без результата >30 мин: {stalled}; очередь читается {os.access(REQUESTS,os.R_OK | os.X_OK)}')


def ordinary_video_search(conn,chat,mid,now):
    """Only routine waits or a completed history sweep can count as no match."""
    from recover_goal_videos import active_card_filter
    jobs=conn.execute("""
        SELECT j.status,j.expires,d.checked,d.reason,d.detail,d.final_checked
        FROM goal_video_jobs j LEFT JOIN goal_video_diagnostics d USING(chat_id,message_id)
        WHERE j.chat_id=? AND j.match_id=? AND j.created BETWEEN ? AND ?
          AND (j.status='pending' OR (j.status='cancelled' AND d.reason='expired'))
    """+active_card_filter(conn),(chat,mid,now-6*3600,now-1800)).fetchall()
    for status,expires,checked,reason,detail,sweep in jobs:
        if status=='pending':
            if not (expires>now and checked and checked>=now-1200 and reason=='waiting'
                    and detail and detail!='desktop_pending' and not detail.startswith('scoreboard_')):
                return False
        elif not (detail=='waiting' and sweep and sweep>=expires-300):
            return False
    return bool(jobs)


def video_jobs():
    from recover_goal_videos import active_card_filter
    now=time.time()
    with db() as conn:
        counts=dict(conn.execute("SELECT status,count(*) FROM goal_video_jobs WHERE (status IN ('editing','uncertain','album_editing','album_uncertain','failed') AND created>?) OR (status='pending' AND expires<?) GROUP BY status",(now-7*86400,now-900)))
        stalled=conn.execute("SELECT count(*) FROM goal_video_jobs j LEFT JOIN goal_video_diagnostics d USING(chat_id,message_id) WHERE j.status='pending' AND j.created<? AND j.expires>? AND coalesce(d.checked,0)<?",(now-1200,now,now-1200)).fetchone()[0]
        missing=conn.execute("""
            SELECT j.chat_id,j.match_id, count(*) n FROM goal_video_jobs j
            LEFT JOIN goal_video_diagnostics d USING(chat_id,message_id)
            WHERE j.created BETWEEN ? AND ? AND
              (j.status='pending' OR (j.status='cancelled' AND d.reason='expired'))
            """+active_card_filter(conn)+"""
            GROUP BY j.chat_id,j.match_id HAVING count(*)>=2
        """,(now-6*3600,now-1800)).fetchall()
        names=[];unmatched=[];album_errors=[]
        covered=0
        tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        fields={row[1] for row in conn.execute('PRAGMA table_info(goal_video_jobs)')}
        diagnostics={row[1] for row in conn.execute('PRAGMA table_info(goal_video_diagnostics)')}
        for chat,mid,n in sorted(missing,key=lambda x:-x[2]):
            label=mid
            if 'payload' in fields:
                row=conn.execute('SELECT payload FROM goal_video_jobs WHERE chat_id=? AND match_id=? LIMIT 1',(chat,mid)).fetchone()
                try:
                    p=json.loads(row[0])
                    label=f"{p['home']} — {p['away']}"
                    if {'match_album_trials','messages'} <= tables and conn.execute("""
                        SELECT 1 FROM match_album_trials a JOIN messages m USING(chat_id,message_id)
                        WHERE a.chat_id=? AND a.status='attached' AND m.human=0
                        AND m.timestamp BETWEEN ? AND ? AND instr(coalesce(m.body,m.text),?)>0
                        LIMIT 1""",(chat,p['kickoff'],p['kickoff']+21600,label+' · ')).fetchone():
                        covered+=1
                        continue
                    if {'match_album_checks','messages'} <= tables:
                        issue=conn.execute("""
                            SELECT a.error FROM match_album_checks a JOIN messages m USING(chat_id,message_id)
                            WHERE a.chat_id=? AND m.human=0 AND m.timestamp BETWEEN ? AND ?
                            AND instr(coalesce(m.body,m.text),?)>0
                            AND a.error IN ('DuplicateClip','sports_inconsistent_score_timeline','FootballError')
                            ORDER BY a.retry_at DESC LIMIT 1""",
                            (chat,p['kickoff'],p['kickoff']+21600,label+' · ')).fetchone()
                        if issue:
                            cause={'DuplicateClip':'повтор ролика в альбоме',
                                   'sports_inconsistent_score_timeline':'противоречие в хронологии Sports.ru',
                                   'FootballError':'не удалось проверить данные матча'}[issue[0]]
                            album_errors.append(f'{label} — {cause}')
                            continue
                    if p.get('competition') and {'detail','final_checked'}<=diagnostics:
                        from goal_videos import domestic_broadcast
                        if not domestic_broadcast(p['competition']) and ordinary_video_search(conn,chat,mid,now):
                            unmatched.append(f'{label} ({n})')
                            continue
                except (ValueError,TypeError,KeyError):pass
            names.append(f'{label} ({n})')
    detail=[]
    if counts:detail.append(f'Ошибки очереди {counts}')
    if stalled:detail.append(f'Без проверки 20 мин — {stalled}')
    if album_errors:detail.append('Нарезка не собрана. '+', '.join(album_errors))
    if names:detail.append('Без отдельных роликов более 30 мин — '+', '.join(names))
    summary='. '.join(detail) or 'Зависших заданий нет'
    if covered:summary+=f'. С итоговой нарезкой вместо отдельных видео — {covered}'
    if unmatched:summary+='. Поиск без совпадений — '+', '.join(unmatched)
    check=result('warn' if detail else 'ok', summary)
    if detail:check['alert_detail']='. '.join(detail)
    return check


def outcome_coverage():
    from forecast_service import JOURNAL, read_observation
    from forecast_notifications import confirmed
    now=time.time()
    if not (JOURNAL/'observations').is_dir():
        return result('warn','Журнал прогнозов недоступен')
    due=[r for p in (JOURNAL/'observations').glob('*.json')
         if now-7*86400 <= (r:=read_observation(p))['kickoff'] <= now-6*3600]
    missing=sum(not confirmed(JOURNAL,r) for r in due)
    return result('warn' if missing else 'ok',
                  f'За 7 дней, спустя 6 ч после старта: подтверждено {len(due)-missing}/{len(due)}. Ожидают: {missing}.')


def live_coverage():
    now=time.time()
    with db() as conn:
        def setting(key, default):
            row=conn.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            return json.loads(row[0]) if row else default
        if not setting('livefootball:enabled',False):
            return result('ok','Трансляции отключены')
        seen=setting('livefootball:seen:'+str(setting('chat_id',0)),{})
        error=setting('livefootball:error','')
        registry=setting('livefootball:sports_registry',{})
    active=[r for r in seen.values() if r.get('status') in ('live','break')
            and 0 <= now-r.get('kickoff',0) < 8*3600]
    stale=sum(now-(r.get('checked') or 0)>900 for r in active)
    broken='sports_match_' in error or 'sports_inconsistent_' in error or 'sports_calendar_' in error
    names=[]
    for key,row in seen.items():
        if row in active and now-(row.get('checked') or 0)>900:
            m=registry.get(key,{}).get('match',{})
            names.append(f"{m['home']} — {m['away']}" if m.get('home') and m.get('away') else key)
    return result('warn' if stale or broken else 'ok',
        f'Трансляций в игре: {len(active)}. Без свежих данных 15 минут: {stale}. '
        + (', '.join(names)+'. ' if names else '')
        + ('Сверяется исправление счёта. ' if 'sports_score_correction_pending' in error else '')
        + ('Сбой резервного источника Sports.ru.' if broken else ''))


def telegram_health(client):
    client.call('getMe')
    webhook=client.call('getWebhookInfo')
    recv=read(HEALTH/'telegram_receive.json');send=read(HEALTH/'telegram_send.json')
    if webhook.get('url'):return result('error','Установлен webhook при работающем long polling')
    if not recv:return result('unknown','API доступен; heartbeat polling ещё не получен')
    age=time.time()-recv.get('checked',0)
    bad=not recv.get('ok') or age>180
    send_bad=send and not send.get('ok') and time.time()-send.get('checked',0)<3600
    return result('error' if bad or send_bad else 'ok',f'API доступен; polling {int(age)} с назад; отправка '+('ошибка' if send_bad else 'последняя успешна' if send.get('ok') else 'ещё не наблюдалась'))


def models(config,vision=False):
    from inference import runner_options
    payload=dict(model=config.get('vision_model','gemma3:4b') if vision else config['model'],stream=False,
                 messages=[dict(role='user',content='Ответь только ОК')],options=runner_options(num_predict=24,temperature=0))
    endpoint=config['ollama_url']+'/api/chat'
    if vision:
        from PIL import Image
        from visual_context import jpeg
        stream=io.BytesIO();Image.new('RGB',(128,128),'red').save(stream,format='PNG')
        payload['messages']=[dict(role='user',content='Какой цвет на изображении? Ответь одним словом.',images=[jpeg(stream.getvalue())])]
        payload['options']=dict(num_ctx=4096,num_predict=24,temperature=0)
        endpoint=config.get('vision_url') or endpoint
    started=time.monotonic();response=http_json(endpoint,payload,timeout=75);seconds=time.monotonic()-started
    text=response.get('message',{}).get('content','').strip()
    valid=bool(text) and (not vision or 'красн' in text.lower() or 'red' in text.lower())
    return result('error' if not valid else 'warn' if seconds>60 else 'ok',f'Ответ за {seconds:.1f} с; '+('визуальная проба верна' if vision and valid else 'ответ получен' if valid else 'проба не пройдена'))


def coverage(rows,known,today,load_match):
    import soccer365_football as soccer
    from forecast_service import competition_kind
    expected=set();missing=set();other_day=0;unverified=0
    names=[];issues=[]
    for row in rows:
        key=(competition_kind(row['competition']),soccer.live_identity(row['home']),soccer.live_identity(row['away']))
        if not key[0]:continue
        if key in known:
            expected.add(key);continue
        # Listing can retain yesterday's finished games after midnight.
        # Only the individual match's timestamp establishes its calendar day.
        try:
            match=load_match(row)
            if datetime.fromtimestamp(match.kickoff,MOSCOW).date()!=today:
                other_day+=1;continue
        except Exception as exc:
            unverified+=1
            issues.append(f"{row['competition']} · {row['home']} — {row['away']} · {row.get('id','?')} · "
                          f"ожидалась {today}, дата карточки недоступна ({type(exc).__name__})")
            continue
        if key not in missing:names.append(f"{row['home']} — {row['away']}")
        expected.add(key);missing.add(key)
    detail=f'Матчи сегодня: {len(expected)}; без записи прогноза: {len(missing)}; матчи другой даты исключены: {other_day}'
    if missing:detail+=' · '+', '.join(names)
    if unverified:detail+=f'; дата не подтверждена: {unverified} · '+' · '.join(issues)
    if missing or unverified:
        detail+=datetime.now(MOSCOW).strftime(' · %d.%m %H:%M МСК')+' · повтор через ~5 мин. Сводка может быть неполной. При повторении проверьте календарь.'
    return dict(result('warn' if missing or unverified else 'ok' if expected else 'unknown',detail),
                expected=len(expected),missing=len(missing),unverified=unverified,issues=issues)


def coverage_rows(day, journal, primary, matches, cached_rows):
    """Include the cycle's confirmed fixtures, even after they leave the live listing."""
    from sports_identity import competition_key
    labels=dict(epl='Чемпионат Англии',seriea='Чемпионат Италии',laliga='Чемпионат Испании',
                bundesliga='Чемпионат Германии',ligue1='Чемпионат Франции',rpl='Премьер-лига России')
    snapshot=read(Path(journal)/'calendar_today.json')
    rows=[]
    if snapshot.get('day')==day.isoformat() and 0 <= time.time()-snapshot['checked'] < 7200:
        rows.extend(r for r in snapshot['fixtures']
                    if datetime.fromtimestamp(r['kickoff'],MOSCOW).date()==day)
    rows.extend(dict(home=m.home,away=m.away,competition=labels.get(competition_key(m.competition),m.competition),
                     fixture=m) for m in matches)
    from forecast_service import competition_kind
    from soccer365_football import live_identity
    def key(r):
        return competition_kind(r['competition']),live_identity(r['home']),live_identity(r['away'])
    verified={key(r) for r in rows}
    rows.extend(r for r in primary if all(r.get(k) for k in ('home','away','competition'))
                and key(r) not in verified)
    return rows or cached_rows


def reuse_finished_dates(rows):
    """Use verified final cards before spending the FNK network budget."""
    import kulichki_football as fnk
    try:
        with db() as conn:
            data=conn.execute('SELECT value FROM settings WHERE key=?',(fnk.PREFIX+'fnk_selection',)).fetchone()
        if not data:return rows
        def key(r):return tuple(r.get(k) for k in ('id','home','away'))
        dates={key(r):r['kickoff'] for r in json.loads(data[0])
               if r.get('status')=='finished' and str(r.get('id')).startswith('fnk:')
               and isinstance(r.get('kickoff'),(float,int)) and 0<r['kickoff']<=time.time()}
        return [dict(r,kickoff=dates[key(r)]) if key(r) in dates and 'kickoff' not in r and not r.get('fixture')
                else r for r in rows]
    except (sqlite3.Error,ValueError,TypeError,AttributeError):
        return rows


def sources_and_coverage():
    import kulichki_football as fnk
    import soccer365_football as soccer
    from soccer365_cache import cached
    from soccer365_cooldown import detail,enabled
    from sports_calendar import DatedCalendar
    from forecast_service import JOURNAL,read_observation
    today=datetime.now(MOSCOW).date()
    out={};reachable=0;primary=[]
    try:
        html=fnk.fetch_html(fnk.BASE+'/')
        reachable+=1
        try:rows=fnk.parse_home(html)
        except fnk.FootballError as error:
            if str(error)!='missing_daily_selection':raise
            rows=fnk.parse_calendar(fnk.fetch_html(fnk.BASE+'/trans/?_='+str(time.time_ns())),today)
        primary=rows
        out['ФНК']=result('ok' if rows else 'unknown',f'Распознано матчей — {len(rows)}')
    except Exception as error:
        out['ФНК']=result('error',type(error).__name__)
    matches=[]
    try:
        matches=DatedCalendar()(today)
        reachable+=1
        out['Sports.ru']=result('ok' if matches else 'unknown',f'В календаре матчей — {len(matches)}')
    except Exception as error:
        out['Sports.ru']=result('warn',type(error).__name__)
    out['Сеть/VPN']=result('ok' if reachable==2 else 'warn',f'HTTP-доступ к источникам {reachable}/2 (ФНК и Sports.ru)')
    # Diagnostics never initiate Soccer365 traffic or convert an expired pause into success.
    active=enabled()
    pause=detail() if active else ''
    out['Soccer365']=result('warn' if pause else 'unknown',
        pause.removeprefix('Soccer365 ') or 'Нет свежего календаря в кэше')
    try:
        if not active:out['Soccer365']=result('unknown','Резерв отключён в панели')
        html=cached(soccer.BASE+'/online/&date='+today.isoformat()) if active else None
        rows=soccer.listing(html,include_regions=True) if html else []
        if rows and not pause:
            out['Soccer365']=result('ok',f'В кэше матчей — {len(rows)}')
        rows=reuse_finished_dates(coverage_rows(today,JOURNAL,primary,matches,rows))
        known=set()
        for path in (JOURNAL/'observations').glob('*.json'):
            r=read_observation(path)
            if datetime.fromtimestamp(r['kickoff'],MOSCOW).date()==today:
                known.add((r['kind'],soccer.live_identity(r['home']),soccer.live_identity(r['away'])))
        budget=3
        def lookup(row):
            nonlocal budget
            if 'kickoff' in row:
                from types import SimpleNamespace
                return SimpleNamespace(kickoff=row['kickoff'])
            if row.get('fixture'):return row['fixture']
            if row.get('id','').startswith('fnk:'):
                if budget<=0 or not fnk.valid_url(row.get('url','')):
                    raise ValueError('FNK date unconfirmed')
                budget-=1
                return fnk.parse_broadcast(fnk.fetch_html(row['url']),row)
            return soccer.broadcast(cached(row['url']) or '',row)
        out['Полнота прогнозов']=coverage(rows,known,today,lookup)
    except Exception as error:
        out['Полнота прогнозов']=result('error',type(error).__name__+' при проверке календаря и журнала')
    return out


def youtube_health():
    path=STATE/'youtube_monitor/monitor.sqlite3'
    if not path.exists():return result('ok','Монитор YouTube ещё не настроен')
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5) as db:
        values={k:json.loads(v) for k,v in db.execute('SELECT key,value FROM meta')}
        counts=dict(db.execute('SELECT status,count(*) FROM videos GROUP BY status'))
    if not values.get('started'):return result('ok','Монитор YouTube ещё не активирован')
    age=time.time()-values.get('last_poll',0)
    bad=counts.get('failed',0)+counts.get('uncertain',0)
    issues=[]
    if unit('bubus-youtube-monitor.service')!='active':issues.append('служба неактивна')
    if values.get('worker_error'):issues.append('ошибка обработки видео')
    if bad:issues.append(f'ошибок/неподтверждённых отправок {bad}')
    source=values.get('source_error')
    if age>=600 or source in ('wrong_feed_channel','wrong_feed_entry','channel_identity_changed'):
        issues.append('нет свежей проверки' if not source else f'ошибка источника ({source})')
    detail=f'Последняя успешная проверка {int(age/60)} мин назад; опубликовано {counts.get("published",0)}'
    return result('warn' if issues else 'ok','; '.join(issues+[detail]))


def forecasts():
    missing=[n for n in TIMERS if unit(n)!='active']
    timestamp=command('systemctl','show','bubus-forecast-cycle.service','-p','ExecMainExitTimestampMonotonic','--value')
    uptime=float(Path('/proc/uptime').read_text().split()[0])
    age=uptime-int(timestamp or 0)/1e6
    status=command('systemctl','show','bubus-forecast-cycle.service','-p','Result','--value')
    good=not missing and status=='success' and age<3*3600
    summary=f'Последний цикл {status}, {int(age/60)} мин назад'
    if missing:summary+=' · неактивны '+', '.join(missing)
    return result('ok' if good else 'warn',summary)


def background_services():
    failed=command('systemctl','list-units','--state=failed','--no-legend','--plain').splitlines()
    issues=[line.split()[0] for line in failed if line.startswith('bubus-')
            and line.split()[0]!='bubus-forecast-cycle.service']
    for timer in ('bubus-chat-awards.timer','bubus-chat-memory.timer'):
        if unit(timer)!='active' and timer not in issues:issues.append(timer)
    return result('warn' if issues else 'ok', 'Требуют проверки — '+', '.join(issues) if issues else 'Сбоев нет')


def backup():
    BACKUPS.mkdir(mode=0o700,exist_ok=True)
    day=datetime.now(MOSCOW).date().isoformat();target=BACKUPS/(day+'.tar.gz')
    if target.exists():return
    if shutil.disk_usage(BACKUPS).free<1024**3:raise OSError('backup free space')
    with tempfile.TemporaryDirectory(dir=BACKUPS,prefix='.build-') as tmp:
        folder=Path(tmp);copy=folder/'bot.sqlite3'
        with db() as source:
            with sqlite3.connect(copy) as dest:
                source.backup(dest)
                if dest.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('backup integrity')
        archive=folder/'backup.tar.gz'
        youtube_source=STATE/'youtube_monitor/monitor.sqlite3'
        youtube_copy=folder/'youtube.sqlite3'
        if youtube_source.exists():
            source=sqlite3.connect(youtube_source.resolve().as_uri()+'?mode=ro',uri=True)
            dest=sqlite3.connect(youtube_copy)
            try:
                source.backup(dest)
                if dest.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('youtube backup integrity')
            finally:
                source.close();dest.close()
        extra=[]
        for rel in ('examples.sqlite3','inference.sqlite3','football_expansion/international_results.sqlite3',
                    'football_expansion/rpl_live/forecasts_v1.sqlite3','football_forward/forward_v14.sqlite3',
                    'football_live/forecasts_v7.sqlite3','media_archive/database/archive.sqlite3',
                    'soccer365_cache.sqlite3'):
            path=STATE/rel
            if not path.is_file():continue
            if not path.resolve().is_relative_to(STATE.resolve()):raise ValueError('Database outside state')
            local=folder/rel
            local.parent.mkdir(exist_ok=True,parents=True)
            from contextlib import closing
            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(local)) as dst:
                src.backup(dst,pages=512)
                if dst.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('Database backup integrity')
            extra.append((local,'state/'+rel))
        with tarfile.open(archive,'w:gz',compresslevel=2,dereference=True) as tar:
            from recovery_pack import enrich
            enrich(tar,ROOT)
            for local,rel in extra:tar.add(local,arcname=rel)
            tar.add(copy,arcname='state/bot.sqlite3')
            if youtube_copy.exists():tar.add(youtube_copy,arcname='state/youtube_monitor/monitor.sqlite3')
            for rel in ('state/config.json','data/examples.jsonl','state/football_forecasts'):
                path=ROOT/rel
                if path.exists() and not path.is_symlink():
                    for item in (path.rglob('*') if path.is_dir() else [path]):
                        if item.is_file() and not item.is_symlink() and item.resolve().is_relative_to(ROOT.resolve()):
                            tar.add(item,arcname=item.relative_to(ROOT),recursive=False)
        checksum=digest(archive)
        os.chmod(archive,0o600);os.replace(archive,target)
        atomic(target.with_suffix('.json'),dict(checked=time.time(),sha256=checksum,size=target.stat().st_size,sqlite='ok'))
    # Only our own dated files; do not touch pre-existing maintenance backups.
    for old in sorted(BACKUPS.glob('????-??-??.tar.gz'))[:-7]:
        if old.resolve().parent==BACKUPS.resolve():
            old.unlink();old.with_suffix('.json').unlink(missing_ok=True)


def backup_health():
    files=sorted(BACKUPS.glob('????-??-??.tar.gz'))
    if not files:return result('warn','Нет ежедневного проверенного локального бэкапа')
    path=files[-1];manifest=read(path.with_suffix('.json'));age=time.time()-manifest.get('checked',0)
    valid=age<30*3600 and manifest.get('size')==path.stat().st_size and manifest.get('sha256')==digest(path)
    return result('ok' if valid else 'error',f'Последний бэкап {int(age/3600)} ч назад; контрольная сумма '+('верна' if valid else 'не подтверждена')+'. Хранится на этой ВМ')


def incident_step(previous,checks,now):
    updated={};notices=[]
    for name,value in checks.items():
        # A passive source is panel-only. Coverage, freshness and outages
        # have their own incidents even when the FNK front page is empty.
        if name=='Soccer365':
            continue
        old=previous.get(name,{})
        bad=value['status'] in ('warn','error')
        count=old.get('count',0)+(value['checked']>old.get('observed',0)) if bad else 0
        incident=dict(count=count,notified=old.get('notified',False),last=old.get('last',0),observed=value['checked'])
        if bad and count>=3 and (not incident['notified'] or now-incident['last']>=21600):
            notices.append('⚠ '+name+': '+value.get('alert_detail',value['detail'])[:170]);incident.update(notified=True,last=now)
        elif not bad and incident['notified'] and value['status']=='ok':
            notices.append('✅ '+name+': восстановлено');incident.update(notified=False,last=now)
        updated[name]=incident
    return updated,notices


def run(write=False,deep=False):
    config=load_config();client=Telegram(config['token']);checks={}
    def check(name,fn):
        try:checks[name]=fn()
        except Exception as error:checks[name]=result('error',type(error).__name__+'; подробности скрыты')
    check('Бот',lambda:result('ok' if unit('volodymyr-bot')=='active' else 'error','Служба '+unit('volodymyr-bot')))
    check('Сервер',server);check('Telegram API',lambda:telegram_health(client));check('Telegram Desktop',desktop)
    check('Видео голов',video_jobs);check('Таймеры прогнозов',forecasts)
    check('Фоновые службы',background_services)
    check('Результаты прогнозов',outcome_coverage)
    check('Свежесть трансляций',live_coverage)
    check('YouTube РПЛ',youtube_health)

    from ai_health import (
        primary_health,
        secondary_health,
        vision_health,
    )

    check('AI Qwen3', lambda: primary_health(config))
    check('AI Qwen3.6', secondary_health)
    check('AI Gemma 3', lambda: vision_health(config))
    checks.update(sources_and_coverage())
    old=read(HEALTH/'deep.json');age=time.time()-old.get('checked',0)
    due=deep or age>3600 or (age>240 and any(v['status']!='ok' for v in old.get('checks',{}).values()))
    if due:
        check('Ollama',lambda:models(config));check('Gemma',lambda:models(config,True));check('SQLite',sqlite_check)
        if write:atomic(HEALTH/'deep.json',dict(checked=time.time(),checks={k:checks[k] for k in ('Ollama','Gemma','SQLite')}))
    else:checks.update(old.get('checks',{}))
    if write:
        try:backup()
        except Exception as error:checks['Резервные копии']=result('error',type(error).__name__+' при создании бэкапа')
    if 'Резервные копии' not in checks:check('Резервные копии',backup_health)
    if write:
        try:
            from football_audit import update
            from contextlib import closing
            with closing(db()) as connection:
                update(connection,checks,client,config.get('owner_id'),time.time())
        except Exception as exc:
            checks['Футбольный аудит']=result('warn',type(exc).__name__+' · проверьте историю сверки и журнал доставки')
        try:
            from operations import publish
            publish(checks)
        except Exception as exc:
            checks['Мониторинг']=result('error',type(exc).__name__+' · снимок не обновлён, проверьте доступ к файлам')
        atomic(HEALTH/'report.json',dict(checked=time.time(),components=checks))
        incidents,notices=incident_step(read(HEALTH/'incidents.json'),checks,time.time())
        # Record notification attempt BEFORE send; uncertain delivery is not retried immediately.
        atomic(HEALTH/'incidents.json',incidents)
        if notices:
            try:client.send(config['owner_id'],'🩺 Диагностика Бубуса\n\n'+'\n\n'.join(notices)[:3500])
            except Exception:atomic(HEALTH/'notification_failed.json',dict(checked=time.time(),status='delivery_uncertain_or_unavailable'))
    print(json.dumps(checks,ensure_ascii=False,indent=2))
    return checks


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--write',action='store_true');p.add_argument('--deep',action='store_true');a=p.parse_args();run(a.write,a.deep)
