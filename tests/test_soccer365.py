import dataclasses,json,unittest
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace
from soccer365_football import listing,broadcast,SupplementedScoreboard,BASE,valid_url
from live_football import MOSCOW,Match,FootballError,PREFIX,event_text,scoreboard_text
from goal_videos import caption,Clip
import test_football_posts as imported_fixture

FIX=Path(__file__).parent/'fixtures'
DAY=datetime(2026,11,3,21,tzinfo=MOSCOW).date()
NOW=datetime(2026,11,3,21,tzinfo=MOSCOW).timestamp()
ONLINE=(FIX/'soccer365_online_20261103.html').read_text(encoding='utf-8')
SHAKHTAR=(FIX/'soccer365_shakhtar_20261103.html').read_text(encoding='utf-8')
ROWS=listing(ONLINE)

class Memory:
 def __init__(self):self.data={'chat_id':-100}
 def get(self,k,d=None):return self.data.get(k,d)
 def set(self,k,v):self.data[k]=v

def match_html(row,score=(0,0),status='Не начался',events=''):
 event=json.dumps(dict(**{'@type':'Event'},startDate='2026-11-03T23:00:00+03:00'))
 return f'''<script>var game_id = {row['id'].split(':')[1]};</script><script type="application/ld+json">{event}</script>
 <div id="game_events"><div class="live_game_ht">{row['home']}</div><div class="live_game_at">{row['away']}</div><div class="live_game_goal">{score[0]}</div><div class="live_game_goal">{score[1]}</div><div class="live_game_status">{status}</div>{events}</div>'''

class SoccerTests(unittest.TestCase):
 def test_live_alias_does_not_change_forecast_journal_identity(self):
  from soccer365_football import identity,live_identity
  from forecast_service import fixture_identity,checksum
  self.assertEqual(identity('Ковентри Сити'),'ковентри сити')
  self.assertEqual(live_identity('Ковентри Сити'),live_identity('Ковентри'))
  record=dict(kind='european_league',home='Манчестер Юнайтед',away='Ковентри Сити',kickoff=1796491800)
  expected=checksum(dict(kind=record['kind'],home='манчестер юнайтед',away='ковентри сити',kickoff=record['kickoff']))[:32]
  self.assertEqual(fixture_identity(record),expected)
 def test_real_today_nine_major_games_without_minor_or_youth(self):
  self.assertEqual(len(ROWS),9)
  self.assertIn('Шахтёр',[r['home'] for r in ROWS])
  self.assertTrue(all(r['competition']=='Лига чемпионов УЕФА' for r in ROWS))
 def test_explicit_timezone_not_visible_local_time(self):
  row=next(r for r in ROWS if r['home']=='Шахтёр')
  m=broadcast(SHAKHTAR,row)
  self.assertEqual(datetime.fromtimestamp(m.kickoff,MOSCOW).strftime('%H:%M'),'20:45')
  self.assertEqual(m.status,'live');self.assertEqual(m.source,'Soccer365')
  with self.assertRaises(FootballError):broadcast(SHAKHTAR,dict(row,home='Другая команда'))
 def test_real_goal_timeline_complete_or_no_invented_details(self):
  row=dict(id='s365:2564282',home='Спартак Кострома',away='Волна Ковернино',competition='Кубок России',url=BASE+'/live/match-volna-kovernino-spartak-kostroma-smotret-onlayn/',kickoff=NOW-3600)
  html=(FIX/'soccer365_cup_goals_20261103.html').read_text(encoding='utf-8')
  m=broadcast(html,row)
  self.assertEqual([g.score for g in m.goals],[(0,1),(0,2),(1,2),(1,3)])
  self.assertEqual(m.goals[-1].player,'Кирилл Богданец')
  import re
  epoch=int(re.search(r'var\s+game_start\s*=\s*(\d+)',html)[1])
  self.assertEqual(broadcast(html,{k:v for k,v in row.items() if k!='kickoff'}).kickoff,epoch)
  without_date=re.sub(r'var\s+game_start\s*=\s*\d+;','',html)
  with self.assertRaises(FootballError):broadcast(without_date,{k:v for k,v in row.items() if k!='kickoff'})
 def test_goal_score_mismatch_is_not_fabricated(self):
  row=ROWS[0];events='<div><div class="event_ht">Иван Игрок<div class="live_goal"></div></div><div class="event_min">12\'</div><div class="event_at"></div></div>'
  self.assertEqual(len(broadcast(match_html(row,(1,0),'12 мин.',events),row).goals),1)
  self.assertEqual(broadcast(match_html(row,(2,0),'12 мин.',events),row).goals,())
  self.assertEqual(broadcast(match_html(row,(0,0),'Не начался'),row).home_score,None)
  penalty=events.replace('live_goal','live_pengoal')
  self.assertEqual(broadcast(match_html(row,(1,0),'12 мин.',penalty),row).goals[0].kind,'penalty-goal')
  cancelled=events.replace('live_goal','live_goal_x')
  self.assertEqual(broadcast(match_html(row,(0,0),'12 мин.',cancelled),row).goals,())
 def test_merge_and_restart_no_duplicate_when_fnk_later_adds_match(self):
  store=Memory();now=[NOW];calls=[]
  main=[broadcast(match_html(r),r) for r in ROWS if r['home'] not in ('Шахтёр','Буде-Глимт','ЛАСК')]
  main=[dataclasses.replace(m,id='fnk:'+m.id,source='Футбол на Куличках',home='Атлетико' if m.home=='Атлетико Мадрид' else m.home,away='Бавария' if m.away=='Бавария Мюнхен' else m.away) for m in main]
  def fetch(url):
   calls.append(url)
   if url==BASE+'/online/':return ONLINE
   row=next(r for r in ROWS if r['url']==url)
   return SHAKHTAR if row['home']=='Шахтёр' else match_html(row)
  primary=SimpleNamespace(day=lambda d:(main,now[0]))
  s=SupplementedScoreboard(store,clock=lambda:now[0],primary=primary,fetcher=fetch)
  found,_=s.day(DAY);self.assertEqual(len(found),9);self.assertEqual(len(calls),4)
  sh=next(m for m in found if m.home=='Шахтёр')
  store.set(PREFIX+'seen:-100',{sh.id:sh.state()})
  main.append(dataclasses.replace(sh,id='fnk:new',source='Футбол на Куличках'))
  now[0]+=30
  restarted=SupplementedScoreboard(store,clock=lambda:now[0],primary=primary,fetcher=fetch)
  found,_=restarted.day(DAY)
  self.assertEqual(len(found),9);self.assertEqual([m.id for m in found if m.home=='Шахтёр'],[sh.id])
  self.assertIn('Soccer365',scoreboard_text(found,DAY,now[0]))
  def unavailable(url):raise FootballError('unavailable')
  restarted.fetch=unavailable;now[0]+=30
  found,_=restarted.day(DAY)
  self.assertFalse(any(m.home=='Шахтёр' for m in found))
 def test_fnk_outage_does_not_reannounce_its_known_matches(self):
  main=[broadcast(match_html(r),r) for r in ROWS]
  primary=SimpleNamespace(matches={m.id:m for m in main})
  def unavailable(day):raise FootballError('fnk_unavailable')
  primary.day=unavailable
  calls=[]
  def fetch(url):calls.append(url);return ONLINE
  source=SupplementedScoreboard(clock=lambda:NOW,primary=primary,fetcher=fetch)
  with self.assertRaises(FootballError):source.day(DAY)
  self.assertEqual(calls,[BASE+'/online/'])
 def test_unrelated_hosts_rejected(self):
  for url in ('https://evil.test/games/1/','http://soccer365.ru/games/1/','https://soccer365.ru/account/'):
   self.assertFalse(valid_url(url))
 def test_short_and_full_club_names_merge_before_and_after_restart(self):
  pairs=[('Викинг','Сабах','Викинг','Сабах Масазыр'),
         ('Манчестер Юнайтед','Ковентри','Манчестер Юнайтед','Ковентри Сити'),
         ('АЕК','Реал Мадрид','АЕК Афины','Реал Мадрид'),
         ('Боруссия Д','Бетис','Боруссия Дортмунд','Реал Бетис'),
         ('Лейпциг','Манчестер Сити','РБ Лейпциг','Манчестер Сити')]
  for h,a,sh,sa in pairs:
   with self.subTest(home=h,away=a):
    row=dict(ROWS[0],home=sh,away=sa)
    supplemental=broadcast(match_html(row),row)
    main=dataclasses.replace(supplemental,id='fnk:test',home=h,away=a,source='Футбол на Куличках')
    store=Memory()
    for announced in (False,True):
     if announced:store.set(PREFIX+'seen:-100',{supplemental.id:supplemental.state()})
     source=SupplementedScoreboard(store,clock=lambda:NOW,primary=SimpleNamespace(day=lambda d:([main],NOW)),fetcher=lambda url:match_html(row))
     source.selected=[row];source.list_at=NOW
     result,_=source.day(DAY)
     self.assertEqual(len(result),1)
     self.assertEqual(result[0].id,supplemental.id if announced else main.id)
 def test_similar_clubs_are_not_collapsed(self):
  from soccer365_football import identity
  for left,right in [('АЕК Афины','АЕК Ларнака'),('Боруссия Дортмунд','Боруссия М'),('Динамо Москва','Динамо Махачкала')]:
   self.assertNotEqual(identity(left),identity(right))
 def test_midnight_keeps_fnk_ownership_of_recent_matches(self):
  now=datetime(2026,11,4,0,15,tzinfo=MOSCOW).timestamp()
  main=[dataclasses.replace(broadcast(match_html(r),r),id='fnk:'+r['id']) for r in ROWS]
  primary=SimpleNamespace(matches={m.id:m for m in main},day=lambda d:([],now))
  calls=[]
  def fetch(url):
   calls.append(url)
   if url!=BASE+'/online/':raise FootballError('must_not_refetch_fnk_game')
   return ONLINE
  source=SupplementedScoreboard(clock=lambda:now,primary=primary,fetcher=fetch)
  found,_=source.day(datetime(2026,11,4).date())
  self.assertEqual(found,[])
  self.assertEqual(calls,[BASE+'/online/'])

class SoccerDeliveryTests(unittest.TestCase):
 setUp=imported_fixture.PostTests.setUp
 tearDown=imported_fixture.PostTests.tearDown
 send=imported_fixture.PostTests.send
 edit=imported_fixture.PostTests.edit
 tick=imported_fixture.PostTests.tick
 rows=imported_fixture.PostTests.rows
 video_row=imported_fixture.PostTests.video_row
 def test_soccer_goal_uses_same_post_and_telegram_video_queue(self):
  from live_football import Goal
  self.source.name='Футбол на Куличках + Soccer365'
  self.match=dataclasses.replace(self.match,id='s365:2549489',home='Шахтёр',away='Спортинг Лиссабон',source='Soccer365',url=BASE+'/live/match-shahter-sporting-lissabon-smotret-onlayn/')
  self.store.set(PREFIX+'seen:-100',{self.match.id:self.match.state()})
  g=Goal('soccer-goal',(1,0),'30′','Иван Игрок','goal','Гол: Иван Игрок.')
  self.tick((1,0),(g,))
  row=self.video_row();self.assertIsNotNone(row)
  job=json.loads(row[5]);self.assertEqual(job['match_url'],self.match.url)
  rendered=str(caption(job,Clip('idmanvideo',1,self.now[0],'','')))
  self.assertIn('Soccer365',rendered);self.assertNotIn('Футбол на Куличках',rendered)
  count=len(self.telegram.sent);self.tick((1,0),(g,));self.assertEqual(len(self.telegram.sent),count)
