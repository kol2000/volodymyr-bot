"""Short-lived, chat-wide style cues. No per-user profiles or persistent scores."""
import re
import sqlite3
import time

LABELS = {'neutral':'Нейтральное', 'good':'Хорошее', 'playful':'Весёлое',
          'grumpy':'Раздражённое', 'serious':'Серьёзное', 'football':'Футбольное'}
MODES = ('off','auto',*LABELS)
CUES = {
    'good':'Ответь тепло, с лёгким оптимизмом, без дежурных комплиментов.',
    'playful':'Подхвати деталь реплики и обыграй её неожиданным сравнением. Не повторяй прошлую шутку.',
    'grumpy':'Коротко поворчи про сам вопрос или про свою работу в чате. Без вымышленных историй, людей, занятий и личных выпадов.',
    'serious':'Скажи прямо и сдержанно, без подколов и шуток.',
    'football':'Передай азарт трибуны одной короткой реакцией. Не добавляй событий, имён или счёта.',
}


def resolve(db, chat, mode, now=None):
    if mode not in MODES or mode=='off':
        return 'off'
    if mode!='auto':
        return mode
    if not chat:
        return 'neutral'
    now=time.time() if now is None else now
    try:
        # A burst of votes on one answer counts at most once in either direction.
        votes=db.execute('''SELECT v.message_id, avg(v.direction*(1-(?-v.timestamp)/3600.0))
            FROM salary_votes v JOIN messages m USING(chat_id,message_id)
            WHERE v.chat_id=? AND v.timestamp BETWEEN ? AND ? AND m.human=0 AND m.rateable=1
            GROUP BY v.message_id ORDER BY max(v.timestamp) DESC, v.message_id DESC LIMIT 4''',(now,chat,now-3600,now))
        score=sum(max(-1,min(1,value)) for _,value in votes)
        activity,goal=db.execute('''SELECT sum(human*(1-(?-timestamp)/900.0)),
            max(CASE WHEN human=0 AND answer_mode='football' AND
                (text LIKE '⚽ Счет изменился%' OR text LIKE '⚽ Счёт изменился%') THEN timestamp END)
            FROM messages WHERE chat_id=? AND timestamp BETWEEN ? AND ?''',
            (now,chat,now-900,now)).fetchone()
    except (sqlite3.Error,TypeError,ValueError):
        return 'neutral'
    if goal is not None and now-goal<600:
        return 'football'
    if score<=-1.6:
        return 'grumpy'
    if score>=2 or (score>0.5 and (activity or 0)>=3):
        return 'playful'
    if score>=0.5:
        return 'good'
    if score>=0 and (activity or 0)>=3:
        if (now//3600+3)%24<7:
            return 'serious'
        return 'playful' if activity>=5 else 'good'
    return 'neutral'


def apply(job, state):
    job.pop('_mood',None)
    job.pop('_chat_activity',None)
    if state not in CUES or job.get('_persona') not in ('ironic','commentator'):
        return
    if any(job.get(k) for k in ('_serious','_calm','response_control','detailed','_revision',
            'utility','random_quote','request_updates','visual_context','factcheck','tease_target')):
        return
    text=job['text'].casefold()
    if re.search(r'без (?:шуток|подколов)|не шути|серь[её]зно|не смешно|не до шуток|://',text):
        return
    if state=='football' and not re.search(r'\b(?:го+л\w*|матч\w*|футбол\w*|тайм\w*|сейв\w*|забил\w*|пенальти|офсайд\w*)\b',text):
        return
    if state in ('grumpy','serious') and re.search(r'пошути|шутк\w*|рассмеши',text):
        return
    if state=='grumpy' and (job.get('_sarcasm')=='off' or job.get('automatic')):
        return
    if state in ('serious','grumpy'):
        job['_sarcasm']='off'
    job['_mood']=state
    if re.search(r'\b(?:чем занимаешься|что делаешь|шо делаешь)\b',text):
        job['_chat_activity']=True
