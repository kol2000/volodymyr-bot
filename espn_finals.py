"""Read-only league results. Each date/league is fetched once per collection cycle."""
import json
import re
import time
import unicodedata
import urllib.request
from datetime import datetime, timezone

from live_football import FootballError, Match, Goal
from soccer365_football import live_identity
from sports_identity import competition_key

LEAGUES = {'epl': ('eng.1', 'EPL'), 'laliga': ('esp.1', 'LaLiga'),
           'seriea': ('ita.1', 'SerieA'), 'bundesliga': ('ger.1', 'Bundesliga'),
           'ligue1': ('fra.1', 'Ligue1')}
_CACHE = {}
# Explicit cross-provider names, separate from the immutable forecast identities.
UECL = {
    'Аталанта':'Atalanta', 'Мьелльбю':'Mjällby AIF', 'Интер Эскальдес':"Inter D'Escaldes",
    'Орхус':'AGF', 'Гент':'KAA Gent', 'Бранн':'SK Brann', 'Панатинаикос':'Panathinaikos',
    'Брайтон':'Brighton & Hove Albion', 'ЦСКА София':'CSKA Sofia', 'Тун':'FC Thun',
    'Аякс':'Ajax Amsterdam', 'Хетафе':'Getafe', 'Борац Баня-Лука':'Borac Banja Luka',
    'Рига':'Riga FC', 'Брага':'Braga', 'Эгнатия':'Egnatia', 'Копенгаген':'F.C. København',
    'Университатя Крайова':'Universitatea Craiova', 'Црвена Звезда':'Red Star Belgrade',
    'Трабзонспор':'Trabzonspor', 'Жальгирис Каунас':'Kauno Zalgiris', 'Фрайбург':'SC Freiburg',
    'Пафос':'Pafos', 'Хартс':'Heart of Midlothian', 'Яблонец':'Jablonec', 'Иберия 1999':'Iberia 1999',
    'Твенте':'FC Twente', 'Кайрат':'Kairat Almaty', 'Лугано':'FC Lugano', 'Сент-Труйден':'Sint-Truidense',
    'Нордшелланд':'FC Nordsjælland', 'КуПС':'KuPS Kuopio', 'Монако':'AS Monaco',
    'Линкольн Ред Импс':'Lincoln Red Imps', 'Мидтьюлланд':'FC Midtjylland', 'Хайдук':'Hajduk Split',
    'Линкольн':'Lincoln Red Imps', 'Линкольн Гибралтар':'Lincoln Red Imps', 'Хайдук Сплит':'Hajduk Split',
}
EXTRA = {
    'Осасуна': ['Osasuna'], 'Малага': ['Malaga'], 'Сельта': ['Celta Vigo'],
    'Атлетик Бильбао': ['Athletic Club'], 'Эльче': ['Elche'],
    'Кёльн': ['FC Cologne'], 'Эльферсберг': ['SV Elversberg'],
    'Алавес': ['Alaves'], 'Расинг Сантандер': ['Racing Santander'],
    'Атлетико Мадрид': ['Atletico Madrid'], 'Эспаньол': ['Espanyol'],
    'Бавария Мюнхен': ['Bayern Munich'], 'Байер 04': ['Bayer Leverkusen'],
    'Боруссия Мёнхенгладбах': ['Borussia Monchengladbach'],
    'Милан': ['AC Milan'], 'Рома': ['AS Roma'], 'Интер': ['Inter Milan'],
    'Лилль': ['Lille'], 'Брест': ['Brest'], 'Ренн': ['Rennes'],
    'Лион': ['Lyon'], 'Марсель': ['Marseille'], 'Страсбур': ['Strasbourg'],
}


def normalized(name):
    text = ''.join(c for c in unicodedata.normalize('NFKD', name.casefold())
                   if not unicodedata.combining(c))
    return ' '.join(x for x in re.findall('[a-z0-9]+', text)
                    if x not in {'cf', 'fc', 'ud', 'sv', 'sc', 'vfb', 'rc', 'ogc', 'tsg', 'sco'})


def aliases(league, club):
    from football_soccer365_v8_mapping_v1 import RAW_MAPPING
    pairs = [line.split('|') for line in RAW_MAPPING[league].splitlines() if '|' in line]
    rows = [(ru, en) for ru, en in pairs if live_identity(ru) == live_identity(club)]
    if len(rows) != 1:
        raise FootballError('espn_unknown_club')
    ru, en = rows[0]
    return {normalized(n) for n in [en, *EXTRA.get(ru, [])]} - {''}


def scoreboard(slug, day):
    now = time.monotonic()
    key = slug, day
    if key in _CACHE and now < _CACHE[key][0]:
        data = _CACHE[key][1]
        if data is None:
            raise FootballError('espn_cooldown')
        return data
    _CACHE[key] = (now + 90, None)
    url = f'https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={day}'
    with urllib.request.urlopen(url, timeout=7) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        raise FootballError('espn_large_response')
    data = json.loads(raw)
    _CACHE[key] = (now + 180, data)
    return data


def final(record, fetch=scoreboard):
    return _verified_score(record, fetch, live=False)


def confirms_schedule(match, fetch=scoreboard):
    record=dict(home=match.home, away=match.away, kickoff=match.kickoff,
                competition=match.competition, match_id=match.id, kind='european_league')
    try:
        return _verified_score(record, fetch, live=False, scheduled=True) is True
    except (FootballError, OSError, ValueError):
        return False


def confirms_correction(match, fetch=scoreboard):
    """Only for a disputed score. Live observations never settle forecasts."""
    record=dict(home=match.home,away=match.away,kickoff=match.kickoff,
                competition=match.competition,match_id=match.id,kind='sports_correction')
    try:
        other=_verified_score(record,fetch,live=match.status in ('live','break'))
    except (FootballError,OSError,ValueError):
        return False
    if match.status=='finished':
        if [g.score for g in match.goals]!=[g.score for g in other.goals]:
            return False
    return (match.status in ('live','break','finished') and match.kickoff==other.kickoff
            and (match.home_score,match.away_score)==(other.home_score,other.away_score))


def country_names(team):
    from national_team_names import NATIONAL_NAMES, NATIONAL_CANONICAL
    key=NATIONAL_CANONICAL.get(team.casefold(),team.casefold())
    names={normalized(n) for n in NATIONAL_NAMES.get(key,()) if n.isascii()}-{''}
    if not names:
        raise FootballError('espn_unknown_country')
    return names


def regulation_goals(event, fixture, sides, scores):
    if event['status']['period']!=2:
        raise FootballError('espn_not_regulation')
    ids=[sides[k]['team']['id'] for k in ('home','away')]
    if not all(ids) or ids[0]==ids[1]:
        raise FootballError('espn_invalid_sides')
    goals=[]
    running=[0,0]
    for item in fixture['details']:
        if item.get('shootout'):
            raise FootballError('espn_shootout')
        if not item.get('scoringPlay'):
            continue
        clock=re.fullmatch(r"(\d{1,2})'(?:\+(\d{1,2})')?",item['clock']['displayValue'])
        if not clock or not 1<=int(clock[1])<=90 or item['scoreValue']!=1:
            raise FootballError('espn_goal_unverified')
        running[ids.index(item['team']['id'])]+=1
        minute=clock[1]+('+'+clock[2] if clock[2] else '')+'′'
        player=item['athletesInvolved'][0]['displayName']
        kind='own-goal' if item.get('ownGoal') else 'penalty-goal' if item.get('penaltyKick') else 'goal'
        goals.append(Goal(f"espn:{event['id']}:{len(goals)+1}",tuple(running),minute,player,kind,''))
    if running!=list(map(int,scores)):
        raise FootballError('espn_incomplete_goals')
    return tuple(goals)


def _verified_score(record, fetch, *, live, scheduled=False):
    friendly=(not live and record['kind']=='national' and record['competition']=='Товарищеские матчи (сборные)')
    league = LEAGUES.get(competition_key(record['competition']))
    conference=record['kind']=='sports_correction' and competition_key(record['competition'])=='uecl'
    if conference:
        slug='uefa.europa.conf'
        if not all(record[k] in UECL for k in ('home','away')):
            raise FootballError('espn_unknown_club')
        home,away=[{normalized(UECL[record[k]])} for k in ('home','away')]
    elif friendly:
        slug='fifa.friendly'
        home,away=[country_names(record[k]) for k in ('home','away')]
    elif not league or record['kind'] not in ('european_league','sports_correction'):
        raise FootballError('espn_unsupported')
    else:
        slug, mapping = league
        home, away = [aliases(mapping, record[key]) for key in ('home', 'away')]
    day = datetime.fromtimestamp(record['kickoff'], timezone.utc).strftime('%Y%m%d')
    if home & away:
        raise FootballError('espn_ambiguous_names')
    try:
        data = fetch(slug, day)
        if [x['slug'] for x in data['leagues']] != [slug]:
            raise FootballError('espn_wrong_league')
        rows = []
        for event in data['events']:
            fixture, = event['competitions']
            sides = {x['homeAway']: x for x in fixture['competitors']}
            if len(fixture['competitors']) != 2 or set(sides) != {'home','away'}:
                continue
            if (normalized(sides['home']['team']['displayName']) in home
                    and normalized(sides['away']['team']['displayName']) in away):
                rows.append((event, sides))
        (event, sides), = rows
        status = event['status']['type']
        if not re.fullmatch(r'\d+', event['id']):
            raise FootballError('espn_bad_id')
        if scheduled:
            kick = datetime.fromisoformat(event['date'].replace('Z','+00:00'))
            return (status['name']=='STATUS_SCHEDULED' and status['state']=='pre'
                    and status['completed'] is False and kick.tzinfo is not None
                    and kick.timestamp()==record['kickoff'])
        if live:
            if status['state']!='in' or status['completed'] is not False or status['name'] not in (
                    'STATUS_FIRST_HALF','STATUS_HALFTIME','STATUS_SECOND_HALF'):
                raise FootballError('espn_not_live')
        elif (status['name'] != 'STATUS_FULL_TIME' or status['state'] != 'post'
                or status['completed'] is not True):
            raise FootballError('espn_not_full_time')
        kick = datetime.fromisoformat(event['date'].replace('Z','+00:00'))
        if not kick.tzinfo or kick.astimezone(timezone.utc).strftime('%Y%m%d') != day:
            raise FootballError('espn_wrong_date')
        scores = [sides[s]['score'] for s in ('home','away')]
        if not all(re.fullmatch(r'\d{1,2}', x) and int(x) <= 30 for x in scores):
            raise FootballError('espn_score')
        if friendly and kick.timestamp()!=record['kickoff']:
            raise FootballError('espn_wrong_kickoff')
        verify_goals=friendly or (record['kind']=='sports_correction' and not live)
        goals=regulation_goals(event,event['competitions'][0],sides,scores) if verify_goals else ()
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise FootballError('espn_unverified') from exc
    return Match(record['match_id'], record['competition'], record['home'], record['away'],
                 kick.timestamp(), 'live' if live else 'finished', status['name'] if live else 'FT', *map(int, scores),
                 'https://www.espn.com/soccer/match/_/gameId/' + event['id'],
                 source='ESPN', checked=time.time(), goals=goals)
