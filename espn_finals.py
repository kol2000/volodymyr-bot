"""Read-only league results. Each date/league is fetched once per collection cycle."""
import json
import re
import time
import unicodedata
import urllib.request
from datetime import datetime, timezone

from live_football import FootballError, Match
from soccer365_football import live_identity
from sports_identity import competition_key

LEAGUES = {'epl': ('eng.1', 'EPL'), 'laliga': ('esp.1', 'LaLiga'),
           'seriea': ('ita.1', 'SerieA'), 'bundesliga': ('ger.1', 'Bundesliga'),
           'ligue1': ('fra.1', 'Ligue1')}
_CACHE = {}
EXTRA = {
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


def confirms_correction(match, fetch=scoreboard):
    """Only for a disputed score. Live observations never settle forecasts."""
    record=dict(home=match.home,away=match.away,kickoff=match.kickoff,
                competition=match.competition,match_id=match.id,kind='european_league')
    try:
        other=_verified_score(record,fetch,live=match.status in ('live','break'))
    except (FootballError,OSError,ValueError):
        return False
    return (match.status in ('live','break','finished') and match.kickoff==other.kickoff
            and (match.home_score,match.away_score)==(other.home_score,other.away_score))


def _verified_score(record, fetch, *, live):
    league = LEAGUES.get(competition_key(record['competition']))
    if not league or record['kind'] != 'european_league':
        raise FootballError('espn_unsupported')
    slug, mapping = league
    day = datetime.fromtimestamp(record['kickoff'], timezone.utc).strftime('%Y%m%d')
    home, away = [aliases(mapping, record[key]) for key in ('home', 'away')]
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
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise FootballError('espn_unverified') from exc
    return Match(record['match_id'], record['competition'], record['home'], record['away'],
                 kick.timestamp(), 'live' if live else 'finished', status['name'] if live else 'FT', *map(int, scores),
                 'https://www.espn.com/soccer/match/_/gameId/' + event['id'],
                 source='ESPN', checked=time.time())
