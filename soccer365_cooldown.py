"""Share source-requested pauses between bot and research workers. No CAPTCHA bypass."""
import json,os,tempfile,time,math
from pathlib import Path
from email.utils import parsedate_to_datetime
from live_football import FootballError
FILE=Path(__file__).resolve().parent/'state/soccer365_cooldown.json'

def check():
 try:data=json.loads(FILE.read_text(encoding='utf-8'))
 except (OSError,ValueError):return
 if not isinstance(data,dict) or type(data.get('until')) not in (int,float) or not math.isfinite(data['until']):return
 if time.time()<data.get('until',0):
  reason='captcha_required' if data.get('reason')=='captcha_required' else 'retry_after'
  raise FootballError('soccer365_'+reason+'_cooldown')

def remember(headers):
 captcha=headers.get('X-Captcha','').lower()=='required'
 value=headers.get('Retry-After','')
 if not captcha and not value:return
 try:delay=float(value)
 except ValueError:
  try:delay=parsedate_to_datetime(value).timestamp()-time.time()
  except (ValueError,TypeError,OverflowError):delay=3600 if captcha else 60
 delay=max(30,min(delay,86400))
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
