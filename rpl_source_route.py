"""Route only the RPL source through the LAN gateway; restore on failed HTTPS probe."""
import ipaddress
import json
from pathlib import Path
import socket
import subprocess
import urllib.request
import urllib.error
import time

HOST='rplstat.ru'
GATEWAY='192.168.1.1'
DEVICE='ens18'
STATE=Path('/var/lib/bubus-rpl-route/addresses.json')

def addresses():
 values=sorted({r[4][0] for r in socket.getaddrinfo(HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
 if not values or len(values)>8 or any(not ipaddress.ip_address(v).is_global for v in values):
  raise ValueError('Unexpected public RPL addresses')
 return values

def run(*args):
 return subprocess.check_output(['/usr/sbin/ip',*args],text=True)

def owned(row):
 return row.get('gateway')==GATEWAY and row.get('dev')==DEVICE

def probe(request):
 for delay in (2,6,None):
  try:
   with urllib.request.urlopen(request,timeout=12) as response:
    if response.status!=200 or response.url!='https://'+HOST+'/kalendar/':raise RuntimeError('Invalid RPL response')
    body=response.read(2000001)
    if len(body)>2000000 or b'<html' not in body.lower():raise RuntimeError('Invalid RPL page')
    return
  except (TimeoutError,ConnectionError,urllib.error.URLError) as exc:
   cause=getattr(exc,'reason',exc)
   if delay is None or not isinstance(cause,(TimeoutError,ConnectionError)):raise
   print('Transient RPL connection failure, retry in',delay,'seconds',flush=True)
   time.sleep(delay)

def apply():
 values=addresses();added=[]
 old=json.loads(STATE.read_text()) if STATE.exists() else []
 try:
  for ip in values:
   rows=json.loads(run('-j','route','show',ip+'/32'))
   if rows and not all(owned(r) for r in rows):raise RuntimeError('Conflicting host route')
   if not rows:
    run('route','add',ip+'/32','via',GATEWAY,'dev',DEVICE);added.append(ip)
  # Ownership was verified above. Only a new or repaired route needs a TLS probe.
  if values==old and not added:
   print('RPL host routes unchanged; ownership verified')
   return
  request=urllib.request.Request('https://'+HOST+'/kalendar/',headers={'User-Agent':'Mozilla/5.0 Bubus-RPL/1.0'})
  probe(request)
 except Exception:
  for ip in added:run('route','del',ip+'/32','via',GATEWAY,'dev',DEVICE)
  raise
 for ip in old:
  if ip in values:continue
  if not ipaddress.ip_address(ip).is_global:raise ValueError('Invalid stored address')
  rows=json.loads(run('-j','route','show',ip+'/32'))
  if rows and all(owned(r) for r in rows):run('route','del',ip+'/32','via',GATEWAY,'dev',DEVICE)
 STATE.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
 tmp=STATE.with_suffix('.tmp');tmp.write_text(json.dumps(values));tmp.replace(STATE)
 print('RPL direct route verified; addresses:',len(values))

def refresh():
 # Each failed probe rolls back before the next DNS lookup.
 for delay in (60,150,None):
  try:
   return apply()
  except (TimeoutError,ConnectionError,urllib.error.URLError,socket.gaierror) as exc:
   cause=getattr(exc,'reason',exc)
   if delay is None or not (isinstance(cause,(TimeoutError,ConnectionError)) or
                            isinstance(cause,socket.gaierror) and cause.errno==socket.EAI_AGAIN):raise
   time.sleep(delay)

if __name__=='__main__':refresh()
