"""Anonymous version attribution and feedback cohorts. Never write votes or balances."""
import hashlib
import re
import time
from collections import Counter, defaultdict
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

ACTIVE = ContextVar('quality_call', default=None)
DAY = 86400
ROOT = Path(__file__).resolve().parent
LABELS = {'question':'вопросы','parody':'диалог','automatic':'самостоятельные',
          'factcheck':'факты','links':'ссылки','visual':'зрение','summary':'пересказ',
          'football':'футбол','football_prediction':'прогноз','currency':'валюты'}


@lru_cache(maxsize=1)
def version():
    # Hash only the deployment's static instructions and builders, never personal context.
    h = hashlib.sha256()
    for name in ('prompt.txt','manual_reply_prompt.txt','question_answers.py','persona.py','mood.py',
                 'humor_context.py','turn_context.py','ai_performance.py','dialogue_router.py',
                 'fact_check.py','bot.py','link_reader.py','visual_context.py'):
        path = ROOT / name
        if path.is_file():
            h.update(name.encode())
            h.update(path.read_bytes().replace(b'\r\n',b'\n'))
    return h.hexdigest()[:10]


def observe(payload):
    job = ACTIVE.get()
    if job is not None:
        model = payload.get('model')
        if isinstance(model,str) and re.fullmatch(r'[\w.:/-]{1,120}', model):
            job['_quality_model'] = model


def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS quality_versions(
        chat_id INTEGER, message_id INTEGER, created REAL, model TEXT, prompt TEXT, category TEXT,
        PRIMARY KEY(chat_id,message_id))''')
    db.execute('CREATE INDEX IF NOT EXISTS quality_age ON quality_versions(created)')


def remember(db, job, now):
    if job.get('_outcome') != 'sent' or not job.get('_quality_id'):
        return
    category = 'automatic' if job.get('automatic') else job['_quality_mode']
    model = job.get('_quality_model')
    if job.get('_metrics',{}).get('fallback_answers') or job.get('_local_reply') or job.get('_quality_local'):
        model = None
    db.execute('INSERT OR IGNORE INTO quality_versions VALUES (?,?,?,?,?,?)',
               (job['chat_id'],job['_quality_id'],now,model,version() if model else None,category))
    db.execute('DELETE FROM quality_versions WHERE created<?',(now-30*DAY,))


def cohorts(store, chat, now=None):
    now = time.time() if now is None else now
    args = (chat,now-30*DAY,now)
    with store.db() as db:
        rows = db.execute('''SELECT m.message_id,m.timestamp,coalesce(q.category,m.answer_mode),q.model,q.prompt
            FROM messages m LEFT JOIN quality_versions q USING(chat_id,message_id)
            WHERE m.chat_id=? AND m.timestamp BETWEEN ? AND ? AND m.human=0 AND m.rateable=1''',args).fetchall()
        votes = db.execute('SELECT message_id,direction FROM salary_votes WHERE chat_id=? AND timestamp BETWEEN ? AND ?',args).fetchall()
        issues = db.execute('SELECT message_id,reason FROM answer_issues WHERE chat_id=? AND timestamp BETWEEN ? AND ?',args).fetchall()
    by_id, reasons = defaultdict(Counter), defaultdict(set)
    for mid,direction in votes:
        by_id[mid][direction] += 1
    for mid,reason in issues:
        reasons[mid].add(reason)
    result = defaultdict(Counter)
    for mid,stamp,kind,model,prompt in rows:
        age = (now-stamp)/DAY
        keys = ['30 дней','тип '+LABELS.get(kind,'прочее')]
        if age < 7:
            keys.append('7 дней')
        elif age < 14:
            keys.append('пред. 7 дней')
        keys.append('1–15 дней' if age < 15 else '16–30 дней')
        if model:
            keys.extend(('модель '+model, 'версия '+prompt))
        counts = by_id[mid]
        for key in keys:
            c = result[key]
            c['total'] += 1
            c['rated'] += int(bool(counts))
            c['plus'] += counts[1]
            c['minus'] += counts[-1]
            c.update(reasons[mid])
    return result


def percent(n,d):
    return f'{100*n/d:.1f}%' if d else '—'


def feedback_report(store, chat, detailed=False):
    data = cohorts(store,chat)
    lines = ['Оценки по дате ответа · из сохранённых реплик']
    def line(key):
        c = data[key]
        p,m,n,r = (c[k] for k in ('plus','minus','total','rated'))
        return f'{key}  +{p} −{m} · плюсов {percent(p,p+m)} · оценено {r}/{n} ({percent(r,n)})'
    for key in ('7 дней','пред. 7 дней','30 дней','1–15 дней','16–30 дней'):
        lines.append(line(key))
    if detailed:
        linked = sum(c['total'] for k,c in data.items() if k.startswith('модель '))
        lines.append(f'С известной моделью за 30 дней — {linked}/{data["30 дней"]["total"]}')
        for key in sorted(data,key=lambda k:-data[k]['total']):
            if key.startswith(('тип ','модель ','версия ')):
                lines.append(line(key))
        lines.append('Разбивка за 30 дней. Модель и версия указаны только для размеченных ответов.')
    else:
        lines.append('Разбивка по типам, моделям и версиям — /quality ratings')
    from quality_report import LABELS as reasons
    c = data['30 дней']
    lines.append('Замечания за 30 дней · доля ответов с жалобой')
    lines.append(' · '.join(f'{label} {c[k]} ({percent(c[k],c["total"])})' for k,label in reasons.items()))
    lines.append('Голосов может быть несколько. Жалобы не доказывают ошибку. Оценки добровольные, малая выборка ненадёжна.')
    return '\n'.join(lines)
