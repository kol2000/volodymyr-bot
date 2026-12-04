"""Conservative, read-only price comparison. Never places bets or invents odds."""
import json,math,re,time
from datetime import datetime
from html import escape
from pathlib import Path
from common import HTMLMessage
from live_football import MOSCOW
ROOT=Path(__file__).resolve().parent
STATE=ROOT/'state/pinnacle'
TTL=600
SUPPORTED={'v8_ensemble','rpl_ensemble50','ucl_poisson_elo','uel_math_v1','cup_math_v1','national_math_v1','recent_form_poisson'}
LEAGUES={'англии':'england-premier-league','испан':'spain-la-liga','италии':'italy-serie-a','германии':'germany-bundesliga','франции':'france-ligue-1','португалии':'portugal-primeira-liga','нидерландов':'netherlands-eredivisie','голландии':'netherlands-eredivisie','турции':'turkey-super-league','украины':'ukraine-premier-league'}
# Provider-only bridges: do not modify dictionaries used by model checksums.
CLUB_NAMES=dict(line.split('|',1) for line in '''elversberg|Эльферсберг
эльверсберг|Эльферсберг
ипсвич таун|Ипсвич
халл сити|Халл
ковентри сити|Ковентри
dynamo moscow|Динамо Москва
dinamo moscow|Динамо Москва
ado den haag|АДО Ден Хааг
academico de viseu|Академику Визеу
akhmat grozny|Ахмат
akron togliatti|Акрон
alverca|Алверка
angers|Анже
arouca|Арока
auxerre|Осер
baltika kaliningrad|Балтика
brighton|Брайтон
bukovyna chernivtsi|Буковина
cagliari|Кальяри
cambuur leeuwaarden|Камбюр
casa pia|Каса Пиа
chornomorets odessa|Черноморец Одесса
corum belediyespor|Чорум
coventry city|Ковентри
deportivo la coruna|Депортиво
dynamo makhachkala|Динамо Махачкала
epitsentr kamianets-podilskyi|Эпицентр
estoril|Эшторил
estrela da amadora|Эштрела
excelsior|Эксельсиор
fc koln|Кельн
famalicao|Фамаликан
fortuna sittard|Фортуна Ситтард
fulham|Фулхэм
genclerbirligi|Генчлербирлиги
genoa|Дженоа
getafe|Хетафе
gil vicente|Жил Висенте
hamburger sv|Гамбург
heerenveen|Херенвен
hull city|Халл
ipswich town|Ипсвич
istanbul basaksehir|Истанбул Башакшехир
karpaty lviv|Карпаты
kolos kovalivka|Колос
krylia sovetov|Крылья Советов
kryvbas kriviy rih|Кривбасс
kudrivka|Кудривка
lnz cherkasy|ЛНЗ
le havre|Гавр
leeds united|Лидс
livyi bereg|Левый Берег
lorient|Лорьян
mainz 05|Майнц
moreirense|Морейренсе
nacional da madeira|Насьонал
newcastle united|Ньюкасл
obolon|Оболонь
olympiakos|Олимпиакос
pec zwolle|Зволле
paderborn|Падерборн
paris saint-germain|ПСЖ
polissya zhytomyr|Полесье
racing santander|Расинг
rayo vallecano|Райо Вальекано
rio ave|Риу Аве
rodina moscow|Родина
salzburg|Зальцбург
santa clara|Санта Клара
schalke 04|Шальке
sparta rotterdam|Спарта Роттердам
telstar|Телстар
troyes|Труа
veres rivne|Верес
vitoria guimaraes|Витория Гимарайнш
werder bremen|Вердер
willem ii|Виллем II
zorya luhansk|Заря'''.splitlines())

def competition(record,slug):
 kind=record['kind']
 if kind=='rpl':return slug=='russia-premier-league'
 if kind=='russian_cup':return slug=='russia-cup'
 if kind=='champions_league':return slug=='uefa-champions-league'
 if kind=='europa_league':return slug=='uefa-europa-league'
 if kind=='national':
  from pinnacle_collector import eligible
  name=record['competition'].lower()
  prefixes=[]
  if 'лига наций' in name:prefixes=['uefa-nations-league']
  elif 'товарищ' in name:prefixes=['international-friendlies']
  elif 'квалиф' in name or 'отбор' in name:
   if 'мира' in name or 'чм' in name:prefixes=['fifa-world-cup-qualifiers']
   elif 'европ' in name or 'евро' in name:prefixes=['uefa-euro-qualifiers']
  return eligible(slug) and any(slug.startswith(p) for p in prefixes)
 return any(k in record['competition'].lower() and v==slug for k,v in LEAGUES.items())

def same_team(a,b,national=False):
 from football_expansion_model import team
 kind='NATIONAL' if national else 'CLUB'
 if not national:
  from soccer365_football import identity
  explicit=a.casefold() in CLUB_NAMES or b.casefold() in CLUB_NAMES
  a,b=(CLUB_NAMES.get(v.casefold(),v) for v in (a,b))
  if explicit and identity(a)==identity(b):return True
 x,y=team(a,kind),team(b,kind)
 return not x.startswith('unmapped:') and x==y

def number(v,lo,hi):return type(v) in (float,int) and math.isfinite(v) and lo<=v<=hi

def decide(record,book,now=None):
 now=time.time() if now is None else now
 def skip(reason):return dict(status='skip',reason=reason)
 if record.get('method') not in SUPPORTED:return skip('Нет проверяемых вероятностей математической модели.')
 if record.get('method')=='recent_form_poisson':
  if record.get('kind')!='european_league' or not any(competition(record,slug) for slug in ('turkey-super-league','portugal-primeira-liga','netherlands-eredivisie','ukraine-premier-league')):
   return skip('Для этого турнира требуется профильная математическая модель.')
  history=record.get('evidence',[])
  if len(history)!=2 or not all(type(r.get('matches')) is int and r['matches']>=8 and re.fullmatch(r'[0-9a-f]{64}',r.get('history_sha256','')) for r in history):
   return skip('Недостаточно подтверждённой истории обеих команд для выбора ставки.')
  if not number(record.get('created'),now-86400,now):return skip('Расчёт формы устарел — нужна свежая оценка.')
 if record.get('pending_results') or record.get('data_delay_days'):return skip('Данные модели обновлены не полностью.')
 if record.get('kickoff_verified') is False:return skip('Время начала матча не подтверждено.')
 if not number(record.get('kickoff'),now+300,now+14*86400):return skip('Матч начался или слишком близок к началу.')
 if not book or book.get('schema')!=1:return skip('Свежая линия Pinnacle недоступна.')
 p=record.get('probabilities')
 if not isinstance(p,(list,tuple)) or len(p)!=3 or not all(number(v,0,1) for v in p) or abs(sum(p)-1)>1e-6:return skip('Вероятности модели не подтверждены.')
 matches=[r for r in book.get('matches',[]) if competition(record,r.get('league','')) and r.get('period')=='90_minutes'
  and number(r.get('kickoff'),record['kickoff']-60,record['kickoff']+60)
  and same_team(record['home'],r.get('home',''),record['kind']=='national')
  and same_team(record['away'],r.get('away',''),record['kind']=='national')]
 if len(matches)!=1:return skip('Не удалось однозначно сопоставить матч с линией Pinnacle.')
 row=matches[0]
 if not number(row.get('checked'),now-TTL,now+5):return skip('Коэффициенты устарели — нужна свежая линия.')
 if not re.fullmatch(r'https://www\.pinnacle\.com/en/soccer/[a-z0-9-]+/[a-z0-9-]+/\d+/',row.get('url','')):return skip('Источник коэффициентов не подтверждён.')
 prices=row.get('markets',{});candidates=[]
 def consider(keys,probs,labels):
  odds=[prices.get(k) for k in keys]
  if not all(number(v,1.001,1000) for v in odds) or not all(number(v,0,1) for v in probs):return
  margin=sum(1/o for o in odds)
  if not .99<=margin<=1.18 or abs(sum(probs)-1)>1e-6:return
  for key,prob,odd,label in zip(keys,probs,odds,labels):
   market_p=1/odd/margin
   # Explicit conservative policy, not a calibrated profitability guarantee.
   if .55<=prob<=.95 and 1.35<=odd<=3 and .05<=prob-market_p<=.25 and (prob-.07)*odd-1>=.03:
    candidates.append(dict(market=key,label=label,probability=prob,odds=odd,edge=prob*odd-1,conservative_edge=(prob-.07)*odd-1))
 consider(('home','draw','away'),p,('П1 — '+record['home'],'Ничья','П2 — '+record['away']))
 for line,value in record.get('over',{}).items():
  if str(line) not in ('1.5','2.5','3.5','4.5') or not number(value,0,1):continue
  consider((f'over_{line}',f'under_{line}'),(value,1-value),(f'ТБ {line}',f'ТМ {line}'))
 if not candidates:return skip('Убедительного преимущества по доступным коэффициентам нет.')
 best=max(candidates,key=lambda r:(r['conservative_edge'],r['probability']))
 return dict(best,status='pick',source=row['url'],checked=row['checked'])

def render(decision):
 if decision['status']=='skip':
  return '\n\n🎯 <b>Матч лучше пропустить.</b>\n<i>'+escape(decision['reason'])+'</i>'
 stamp=datetime.fromtimestamp(decision['checked'],MOSCOW).strftime('%H:%M:%S')
 return ('\n\n🎯 <b>Рекомендуемая ставка: '+escape(decision['label'])+'</b>'
  +'\nКоэффициент Pinnacle: <b>'+f'{decision["odds"]:.3f}'+'</b>'
  +' · вероятность модели: <b>'+f'{decision["probability"]:.1%}'+'</b>'
  +'\n<i>Экспериментальный выбор модели. Коэффициент проверен '+stamp+' МСК; перед ставкой проверь актуальный.</i>'
  +'\n<a href="'+escape(decision['source'],quote=True)+'">Линия Pinnacle</a>')

def append(record,text):
 if not (STATE/'enabled.json').exists():return text
 try:
  path=STATE/'latest.json'
  book=json.loads(path.read_text(encoding='utf-8')) if path.exists() and path.stat().st_size<3000000 else None
  result=decide(record,book)
 except (OSError,ValueError,TypeError,KeyError):
  result=dict(status='skip',reason='Не удалось проверить линию Pinnacle.')
 return HTMLMessage(str(text)+render(result))
