"""Share source-requested pauses between bot and research workers. No CAPTCHA bypass."""
import json,os,tempfile,time,math
from pathlib import Path
from email.utils import parsedate_to_datetime
from live_football import FootballError
FILE=Path(__file__).resolve().parent/'state/soccer365_cooldown.json'

def pause():
 try:data=json.loads(FILE.read_text(encoding='utf-8'))
 except (OSError,ValueError):return None
 if not isinstance(data,dict) or type(data.get('until')) not in (int,float) or not math.isfinite(data['until']):return None
 if time.time()>=data['until']:return None
 return dict(until=data['until'],reason='captcha_required' if data.get('reason')=='captcha_required' else 'retry_after')

def enabled():
 import sqlite3
 from contextlib import closing
 path=FILE.with_name('bot.sqlite3')
 if not path.exists():return True
 try:
  with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
   row=db.execute('SELECT value FROM settings WHERE key=?',('livefootball:soccer365:enabled',)).fetchone()
  return row is None or json.loads(row[0]) is True
 except (sqlite3.Error,ValueError,TypeError):
  return False

def check():
 if not enabled():raise FootballError('soccer365_disabled')
 data=pause()
 if data:raise FootballError('soccer365_'+data['reason']+'_cooldown')

def detail():
 from datetime import datetime
 from live_football import MOSCOW
 data=pause()
 if not data:return ''
 reason='требует капчу' if data['reason']=='captcha_required' else 'запросил паузу'
 stamp=datetime.fromtimestamp(data['until'],MOSCOW).strftime('%d.%m %H:%M МСК')
 return 'Soccer365 '+reason+'; запросы приостановлены до '+stamp+'. Полнота данных не подтверждена'

def remember(headers):
 captcha=headers.get('X-Captcha','').lower()=='required'
 value=headers.get('Retry-After','')
 if not captcha and not value:return
 try:delay=float(value)
 except ValueError:
  try:delay=parsedate_to_datetime(value).timestamp()-time.time()
  except (ValueError,TypeError,OverflowError):delay=3600 if captcha else 60
 delay=max(30,delay) if math.isfinite(delay) else 3600
 # Never shorten a server-requested pause.
 current=pause()
 if current and current['until']>=time.time()+delay:return current['reason']
 data=dict(until=time.time()+delay,reason='captcha_required' if captcha else 'retry_after')
 FILE.parent.mkdir(parents=True,exist_ok=True)
 name=None
 try:
  with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=FILE.parent,delete=False) as out:
   name=out.name;json.dump(data,out)
  os.replace(name,FILE)
 finally:
  if name and os.path.exists(name):os.unlink(name)
 return data['reason']

if __name__=='__main__':
 import sys
 if sys.argv[1:]!=['--ready']:raise SystemExit('Use --ready')
 # ExecCondition for the Soccer365-only shadow batch. The main cycle uses check().
 print('Soccer365: passive reserve, skipping scheduled standalone scan')
 raise SystemExit(1)
