"""Daily statistics and exact-score celebrations; preview unless --send."""
import argparse
from datetime import datetime,timedelta
from html import escape
import json
from pathlib import Path
import sqlite3
import time

from common import HTMLMessage
from live_football import MOSCOW
from forecast_service import JOURNAL,checksum,identity,fixture_identity,write_once
from forecast_report_selection import select
from forecast_weekly import summarize,outcome,LABELS


def daily_period(now):
    end=now.astimezone(MOSCOW).replace(hour=0,minute=0,second=0,microsecond=0)
    return end-timedelta(days=1),end


def daily_text(groups,start):
    total={k:sum(g[k] for g in groups.values()) for k in ('total','settled','correct','exact')}
    n=total['settled']
    lines=[f'⚽ <b>Бубус: итоги прогнозов за {start:%d.%m.%Y}</b>', '',
        f'Матчей с прогнозом: <b>{total["total"]}</b>',f'Результатов подтверждено: <b>{n}</b>']
    if n:
        lines += [f'Угадал исход: <b>{total["correct"]}/{n} ({total["correct"]/n:.0%})</b>',
                  f'Точный счёт: <b>{total["exact"]}/{n} ({total["exact"]/n:.0%})</b>']
    else:lines += ['Подтверждённых результатов пока нет — точность ещё не считаю.']
    lines += [f'Ждут подтверждения: <b>{total["total"]-n}</b>','']
    for kind,g in sorted(groups.items()):
        if g['settled']:
            lines.append(f'{escape(LABELS.get(kind,kind))}: исходы {g["correct"]}/{g["settled"]} · точный счёт {g["exact"]}/{g["settled"]}')
    lines += ['','<i>Матчи с началом вчера по МСК. Один прогноз до старта на матч; результат за 90 минут с добавленным временем. Неподтверждённые результаты в точность не входят.</i>']
    return HTMLMessage('\n'.join(lines))


def publish_once(directory,text,sender):
    if not write_once(directory/'attempt.json',dict(text=str(text),created=time.time())):return 'already_attempted'
    try:
        response=sender(HTMLMessage(text))
        if not isinstance(response,dict) or type(response.get('message_id')) is not int:
            raise ValueError('Telegram acknowledgement missing')
        write_once(directory/'sent.json',dict(message_id=response['message_id']))
    except Exception:
        write_once(directory/'uncertain.json',dict(status='manual_review_required'))
        raise
    return 'sent'


def initialize(folder,now):
    folder=Path(folder)
    baseline=[p.stem for p in (folder/'results').glob('*.json')]
    return write_once(folder/'notifications'/'enabled.json',dict(since=now,baseline=baseline))


def confirmed(folder,record):
    path=Path(folder)/'results'/(identity(record)+'.json')
    if not path.exists():return None
    result=json.loads(path.read_text(encoding='utf-8'));score=result.get('score_90')
    if (result.get('forecast_sha256')!=checksum(record) or result.get('match_id')!=record['match_id']
        or result.get('competition')!=record['competition'] or not isinstance(score,list)
        or len(score)!=2 or not all(type(v) is int and 0<=v<=30 for v in score)
        or result.get('actual')!=outcome(score)):
        raise ValueError('Invalid notification result')
    return result


def watch(folder,sender=None,now=None):
    """Consume confirmed local results only; collection belongs to result workers."""
    folder=Path(folder);now=time.time() if now is None else now
    state=folder/'notifications';enabled=json.loads((state/'enabled.json').read_text())
    records=select(folder);sent=[]
    for record in records:
        key=identity(record)
        if key in enabled['baseline'] or record['kickoff']<enabled['since']-86400:continue
        result=confirmed(folder,record)
        if not result or result['score_90']!=record['score']:continue
        score=record['score']
        text=HTMLMessage(f'🎯 <b>БИНГУЛЕТТИ!</b> Точный счёт угадан!\n\n'
            f'<b>{escape(record["home"])} — {escape(record["away"])} · {score[0]}:{score[1]}</b>\n'
            f'Бубус назвал этот счёт до матча. Попал цифра в цифру!')
        directory=state/'bingo'/fixture_identity(record)
        if sender:
            if publish_once(directory,text,sender)=='sent':sent.append(key)
        elif not (directory/'attempt.json').exists():print(text)
    return sent


def telegram_sender():
    from common import STATE,Telegram,load_config
    with sqlite3.connect((STATE/'bot.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as db:
        row=db.execute("SELECT value FROM settings WHERE key='chat_id'").fetchone()
    chat=json.loads(row[0]) if row else None
    if type(chat) is not int or not chat:raise ValueError('No bound chat')
    telegram=Telegram(load_config()['token'])
    return chat,lambda text:telegram.send(chat,text)


def refresh_reports(folder, chat, edit, now):
    """Only edit acknowledged reports when more results have been verified."""
    import re
    _, today = daily_period(now)
    for offset in range(1, 8):
        start = today - timedelta(days=offset)
        directory = Path(folder)/'daily_reports'/str(chat)/start.date().isoformat()
        if not (directory/'sent.json').is_file() or (directory/'uncertain.json').exists():
            continue
        mid = json.loads((directory/'sent.json').read_text())['message_id']
        original = json.loads((directory/'attempt.json').read_text())['text']
        old = re.search(r'Результатов подтверждено: <b>(\d+)</b>', original)
        if not old or type(mid) is not int or mid <= 0:
            continue
        groups = summarize(folder, start, start + timedelta(days=1))
        count = sum(g['settled'] for g in groups.values())
        marker = directory/f'updated-{count}.json'
        if count <= int(old[1]) or marker.exists():
            continue
        text = daily_text(groups, start).replace('с началом вчера по МСК', 'с началом в указанную дату по МСК')
        if not write_once(marker, dict(message_id=mid, text=text, created=time.time())):
            continue
        response = edit(chat, mid, HTMLMessage(text))
        if response.get('message_id') != mid or response.get('chat', {}).get('id') != chat:
            raise ValueError('Report edit not confirmed')
        write_once(directory/f'updated-{count}-sent.json', dict(message_id=mid))
        print('updated_report', start.date(), count)


def refresh_live_reports():
    from common import Telegram, load_config
    chat, _ = telegram_sender()
    refresh_reports(JOURNAL, chat, Telegram(load_config()['token']).edit_text, datetime.now(MOSCOW))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind',choices=['init','daily','watch'])
    parser.add_argument('--send',action='store_true');parser.add_argument('--folder',type=Path,default=JOURNAL)
    args=parser.parse_args();now=datetime.now(MOSCOW)
    if args.kind=='init':print(initialize(args.folder,now.timestamp()));return
    sender=None;chat='preview'
    if args.send:chat,sender=telegram_sender()
    if args.kind=='watch':
        print('bingo_sent',len(watch(args.folder,sender)))
        return
    if args.send and now.hour<10:print('not_due');return
    start,end=daily_period(now);groups=summarize(args.folder,start,end)
    if not groups:print('no_forecasts');return
    text=daily_text(groups,start)
    if not sender:print(text);return
    print(publish_once(args.folder/'daily_reports'/str(chat)/start.date().isoformat(),text,sender))


if __name__=='__main__':main()
