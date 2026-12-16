"""One isolated synthetic dialogue. Input and output use pipes only."""
import json
import sys
import time
from pathlib import Path


def main():
    from bot import Bot, Store
    from check_dialogues import NoTelegram
    from common import bubus_spelling
    from conversation import verification_query
    data=json.load(sys.stdin)
    text=data['question'].strip()
    if verification_query(text) or text.startswith('/') or '://' in text:
        print(json.dumps(dict(answer='В тесте доступны только разговорные реплики без команд, ссылок и поиска.',seconds=0)))
        return
    store=Store(Path('state/preview.sqlite3'))
    store.set('chat_id',-100)
    for key,value in data['settings'].items():
        store.set(key,value)
    bot=Bot(dict(data['config'],owner_id=42),telegram=NoTelegram(),store=store)
    started=time.monotonic()
    answer=bot.generate(dict(chat_id=-100,user_id=7,text=text,reply_to=1,automatic=False,queued_at=time.time()))
    if not answer or answer=='__SILENCE__':
        answer='Ответ не прошёл проверку или модель недоступна.'
    print(json.dumps(dict(answer=bubus_spelling(answer),seconds=round(time.monotonic()-started,2))))


if __name__=='__main__':
    main()
