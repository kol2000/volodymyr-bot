"""Read public Pinnacle soccer DOM. No account, API key, betting or anti-bot bypass."""
import argparse,json,os,re,time
from datetime import datetime,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parent
STATE=ROOT/'state/pinnacle'
MSK=ZoneInfo('Europe/Moscow')
BASE='https://www.pinnacle.com'
LEAGUES={'england-premier-league','spain-la-liga','italy-serie-a','germany-bundesliga','france-ligue-1','russia-premier-league','russia-cup','uefa-champions-league','uefa-europa-league','portugal-primeira-liga','netherlands-eredivisie','turkey-super-league','ukraine-premier-league'}
EXTRACT=r'''els => els.map(el => {
 const row=el.parentElement; const a=row.querySelector('a[href]');
 const buttons=s=>[...row.querySelectorAll(s+' button')].map(b=>({text:b.innerText,disabled:b.disabled||b.getAttribute('aria-disabled')==='true'}));
 let date=row.previousElementSibling;
 while(date && !date.matches('[data-test-id="Events.DateBar"]')) date=date.previousElementSibling;
 return {text:a?.innerText,url:a?.href,date:date?.innerText,
 moneyline:buttons('[data-test-id="moneyline"]'),totals:buttons('[data-test-id="over-under"]')};
})'''

def eligible(slug):
 return slug in LEAGUES or (slug.startswith(('uefa-nations-league','fifa-world-cup-qualifiers','uefa-euro-qualifiers','international-friendlies')) and not re.search(r'women|u\d|youth|club',slug))

def kickoff(value,now):
 value=value.strip().title()
 local=datetime.fromtimestamp(now,MSK)
 if value.startswith(('Today ','Tomorrow ')):
  tomorrow=value.startswith('Tomorrow '); clock=value.split()[1]
  d=local.date()+timedelta(days=int(tomorrow))
  parsed=datetime.strptime(str(d)+' '+clock,'%Y-%m-%d %H:%M').replace(tzinfo=MSK)
 else:
  try:parsed=datetime.strptime(value,'%m/%d/%Y %H:%M').replace(tzinfo=MSK)
  except ValueError:parsed=datetime.strptime(value,'%a, %b %d, %Y %H:%M').replace(tzinfo=MSK)
 return parsed.timestamp()

def parse(row,league,now):
 # Require full-match labels, exact decimal displays and a confirmed future date.
 url=row.get('url') or ''
 if not re.fullmatch(re.escape(BASE)+r'/en/soccer/'+re.escape(league)+r'/[a-z0-9-]+/\d+/',url):return None
 parts=row['text'].splitlines()
 if len(parts)!=3 or not all(t.endswith(' (Match)') for t in parts[:2]):return None
 value=parts[2]
 if re.fullmatch(r'\d{1,2}:\d{2}',value):value=str(row.get('date') or '').split('\n')[0]+' '+value
 try:stamp=kickoff(value,now)
 except ValueError:return None
 if not now+300<stamp<now+14*86400:return None
 def prices(buttons):
  if any(b['disabled'] for b in buttons):return []
  return [float(b['text'].splitlines()[-1]) for b in buttons]
 try:
  money=prices(row['moneyline'])
  if len(money)!=3 or not all(1.001<x<1001 for x in money):return None
  if not 0.99<=sum(1/x for x in money)<=1.18:return None
  markets={k:v for k,v in zip(('home','draw','away'),money)}
  totals=row['totals'];values=prices(totals)
  if len(values)==2 and len(totals)==2:
   labels=[b['text'].splitlines() for b in totals]
   if all(len(x)==2 for x in labels) and labels[0][0]==labels[1][0]:
    line=float(labels[0][0])
    if line in (1.5,2.5,3.5,4.5) and all(1.001<x<1001 for x in values) and 0.99<=sum(1/x for x in values)<=1.18:
     markets.update({f'over_{line}':values[0],f'under_{line}':values[1]})
 except (ValueError,TypeError,KeyError):return None
 return dict(home=parts[0][:-8],away=parts[1][:-8],kickoff=stamp,league=league,url=url,checked=now,markets=markets,period='90_minutes')

def collect():
 os.environ.setdefault('PLAYWRIGHT_NODEJS_PATH',str(ROOT/'state/youtube_monitor/bin/node'))
 os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH',str(ROOT/'state/pinnacle-browsers'))
 from playwright.sync_api import sync_playwright
 rows=[];errors=[];pages=[]
 with sync_playwright() as pw:
  browser=pw.firefox.launch(headless=True)
  context=browser.new_context(locale='en-US',timezone_id='Europe/Moscow')
  page=context.new_page();page.set_default_timeout(20000)
  page.goto(BASE+'/en/soccer/leagues/',wait_until='domcontentloaded',timeout=30000)
  page.locator('a[href*="/soccer/"][href$="/matchups/"]').first.wait_for()
  links=page.locator('a[href]').evaluate_all('(els)=>els.map(e=>e.href)')
  selected={}
  for url in links:
   m=re.fullmatch(re.escape(BASE)+r'/en/soccer/([a-z0-9-]+)/matchups/',url)
   if m and eligible(m[1]):selected[m[1]]=url
  if not selected:raise RuntimeError('No supported public league links')
  for league,url in sorted(selected.items()):
   try:
    page.goto(url,wait_until='domcontentloaded',timeout=30000)
    page.locator('[data-test-id="moneyline"] button').first.wait_for()
    # Date sections hydrate separately. Require a stable rendered snapshot.
    previous=None;stable=0
    for _ in range(12):
     page.wait_for_timeout(750)
     current=page.locator('[data-test-id="moneyline"]').evaluate_all(EXTRACT)
     stable=stable+1 if current==previous else 0
     previous=current
     if stable>=3:break
    if stable<3:raise ValueError('Markets still changing')
    body=page.locator('body').inner_text()
    if not re.search(r'GMT\s*\+03:00',body):raise ValueError('Page timezone unconfirmed')
    if 'Decimal Odds' not in body:raise ValueError('Decimal format unconfirmed')
    now=time.time();raw=page.locator('[data-test-id="moneyline"]').evaluate_all(EXTRACT)
    parsed=[item for row in raw if (item:=parse(row,league,now))]
    rows.extend(parsed);pages.append(dict(league=league,matches=len(parsed),checked=now))
   except Exception as e:errors.append(dict(league=league,error=type(e).__name__))
  browser.close()
 # Conflicting duplicates are excluded, never pick a convenient price.
 unique={};bad=set()
 for row in rows:
  if row['url'] in unique and unique[row['url']]!=row:bad.add(row['url'])
  unique[row['url']]=row
 return dict(schema=1,checked=time.time(),matches=[r for k,r in unique.items() if k not in bad],pages=pages,errors=errors)

def main():
 p=argparse.ArgumentParser();p.add_argument('--write',action='store_true');args=p.parse_args()
 value=collect()
 if args.write:
  STATE.mkdir(parents=True,exist_ok=True)
  temp=STATE/'latest.tmp';temp.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');temp.replace(STATE/'latest.json')
 print(json.dumps(dict(matches=len(value['matches']),pages=value['pages'],errors=value['errors']),ensure_ascii=False))
 if not value['matches']:raise SystemExit(1)
if __name__=='__main__':main()
