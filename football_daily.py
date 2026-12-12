"""Noon Moscow digest: existing schedule first, audited forecasts second.

Each page is reserved before Telegram I/O. Uncertain delivery is never retried
automatically. Restart resumes only pages whose delivery has not been attempted.
"""
import logging
import time
from datetime import datetime
from html import escape

from common import HTMLMessage
from live_football import MOSCOW
from forecast_service import JOURNAL
from forecast_report_selection import select

LOG = logging.getLogger('volodymyr')


def forecast_pages(day, rows):
    rows = sorted((r for r in rows if datetime.fromtimestamp(r['kickoff'], MOSCOW).date() == day),
                  key=lambda r: (r['kickoff'], r['home'], r['away']))
    title = '🔮 <b>Прогнозы на день · ' + day.strftime('%d.%m.%Y') + '</b>\n\n'
    pages, body = [], title
    for r in rows:
        clock = datetime.fromtimestamp(r['kickoff'], MOSCOW).strftime('%H:%M МСК')
        if 'франц' in r['competition'].casefold():
            clock = 'время не подтверждено'
        block = ('⚽ <b>' + escape(r['home'] + ' — ' + r['away']) + '</b>\n'
                 + clock + ' · Счёт: <b>' + ':'.join(map(str, r['score'])) + '</b>'
                 + '\n\n')
        if len((body + block).encode('utf-16-le')) // 2 > 3500:
            pages.append(HTMLMessage(body.rstrip()))
            body = title
        body += block
    if not rows:
        body += 'Подтверждённых рассчитанных прогнозов на этот день пока нет.\n\n'
    pages.append(HTMLMessage(body))
    return pages


def pack(page):
    return dict(text=str(page), reply_markup=getattr(page, 'reply_markup', None),
                prediction_buttons=getattr(page, 'prediction_buttons', None), status='pending')


def prepare(bot, chat, day, folder=JOURNAL):
    rows = select(folder)
    schedule = bot.football.answer(dict(kind='football', day=day.isoformat(), filter='',
                                        forecast_rows=rows), chat)
    # Validate the journal before sending anything. Never silently omit corrupt records.
    forecasts = forecast_pages(day, rows)
    pages = [schedule, *getattr(schedule, 'continuations', []), *forecasts]
    return dict(pages=[pack(p) for p in pages], created=time.time(), status='pending')


def tick(bot, now=None):
    now = time.time() if now is None else now
    local = datetime.fromtimestamp(now, MOSCOW)
    chat = bot.store.get('chat_id')
    if local.hour < 12 or not chat or not bot.allowed(chat) or not bot.football.enabled():
        return
    if now < bot.store.get('blocked_until', 0):
        return
    key = f'football:daily:{chat}:{local.date().isoformat()}'
    state = bot.store.get(key, {})
    if state.get('status') in ('sent', 'uncertain') or now < state.get('retry_at', 0):
        return
    if not state.get('pages'):
        try:
            state = prepare(bot, chat, local.date())
        except Exception as error:
            bot.store.set(key, dict(status='preparing', retry_at=now + 300))
            LOG.warning('Дневная сводка: подготовка отложена (%s)', type(error).__name__)
            return
        bot.store.set(key, state)
    for item in state['pages']:
        if item['status'] == 'sent':
            continue
        if item['status'] != 'pending':
            state['status'] = 'uncertain'
            bot.store.set(key, state)
            return
        if not bot.allowed(chat) or bot.store.get('chat_id') != chat:
            return
        answer = HTMLMessage(item['text'])
        for attr in ('reply_markup', 'prediction_buttons'):
            if item.get(attr):
                setattr(answer, attr, item[attr])
        item['status'] = 'sending'
        bot.store.set(key, state)
        try:
            sent = bot.telegram.send(chat, answer)
            if not isinstance(sent, dict) or not sent.get('message_id'):
                raise ValueError('missing Telegram confirmation')
            if item.get('prediction_buttons'):
                from prediction_buttons import remember
                remember(bot.store, chat, sent['message_id'], answer)
            item.update(status='sent', message_id=sent['message_id'])
            bot.store.set(key, state)
        except Exception as error:
            state['status'] = 'uncertain'
            bot.store.set(key, state)
            LOG.warning('Дневная сводка: отправка не подтверждена (%s)', type(error).__name__)
            return
        time.sleep(1)
    state['status'] = 'sent'
    bot.store.set(key, state)


def worker(bot):
    while True:
        try:
            tick(bot)
        except Exception as error:
            LOG.error('Дневная футбольная сводка: %s', type(error).__name__)
        time.sleep(30)
