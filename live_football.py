"""Football notification state and formatting; the default source is FNK's daily selection."""
import logging
import json
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from common import HTMLMessage
from football_policy import excluded_competition

LOG = logging.getLogger('volodymyr')
MOSCOW = ZoneInfo('Europe/Moscow')
BASE = 'https://www.sport-express.net'
PREFIX = 'livefootball:'
COMMANDS = {'/football', '/football_on', '/football_off', '/football_status',
            '/football_videos_on', '/football_videos_off', '/football_videos_status'}
MONTHS = ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
          'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря')
ACTIVE = {'live', 'break', 'penalties'}
FINISHED = 'finished'
LIVE_INTERVAL = 20
IDLE_INTERVAL = 300
CACHE_SECONDS = 10


def near_match(match, now):
    return (match.status in ACTIVE or
            -6 * 3600 <= match.kickoff - now <= 15 * 60)


class FootballError(Exception):
    """A fixed diagnostic code, never an arbitrary response body or URL."""


class Node:
    def __init__(self, tag='', attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def has(self, cls):
        return cls in self.attrs.get('class', '').split()

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def find(self, cls):
        return next((node for node in self.walk() if node.has(cls)), None)

    def text(self):
        if self.tag in ('script', 'style'):
            return ''
        return ' '.join(child.text() if isinstance(child, Node) else child
                        for child in self.children)


class Document(HTMLParser):
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
            'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Node()
        self.stack = [self.root]
        self.nodes = 0
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.nodes += 1
        if self.nodes > 100000 or len(self.stack) > 200:
            raise FootballError('page_too_complex')
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def text(node):
    return ' '.join(node.text().split()) if node else ''


def status_code(label):
    value = label.casefold().replace('ё', 'е')
    if re.search(r'заверш|окончен', value):
        return FINISHED
    if re.search(r'отлож|перенес|отмен|прерван|приостанов', value):
        return 'paused'
    if re.search(r'не нач|ожида|анонс', value):
        return 'scheduled'
    if 'перерыв' in value:
        return 'break'
    if 'пенальти' in value:
        return 'penalties'
    if (re.search(r'тайм|идет|игра|live', value)
            or re.fullmatch(r"\d{1,3}(?:\s*\+\s*\d{1,2})?\s*(?:['’′]|мин\.?)", value)):
        return 'live'
    return 'unknown'


@dataclass(frozen=True)
class Goal:
    id: str
    score: tuple[int, int]
    minute: str
    player: str
    kind: str
    description: str


@dataclass(frozen=True)
class Match:
    id: str
    competition: str
    home: str
    away: str
    kickoff: float
    status: str
    label: str
    home_score: int | None
    away_score: int | None
    url: str
    extra: str = ''
    goals: tuple[Goal, ...] = ()
    source: str = 'Спорт-Экспресс'
    checked: float = 0
    cancellations: tuple = ()
    verified_correction: bool = False

    def state(self):
        return {'status': self.status, 'score': [self.home_score, self.away_score],
                'extra': self.extra, 'kickoff': self.kickoff}


def parse_page(html, day):
    """Read only score cards below the exact supported competition headings."""
    root = Document(html).root
    centre = root.find('se-matchcenter-sports-list')
    if not centre:
        raise FootballError('unexpected_page')
    expected = f'{day.day:02d} {MONTHS[day.month - 1]} {day.year}'
    actual = text(centre.find('se-matchcenter-sports-list__date'))
    if actual.lstrip('0') != expected.lstrip('0'):
        raise FootballError('wrong_page_date')
    matches = {}
    for group in centre.walk():
        if not group.has('se-competition-titled-block'):
            continue
        title = text(group.find('se-competition-titled-block__title')).casefold()
        if re.fullmatch(r'чемпионат россии\. премьер-лига', title):
            competition = 'РПЛ'
        elif re.fullmatch(r'(?:fonbet |фонбет )?кубок россии', title):
            competition = 'Кубок России'
        else:
            continue
        for card in group.walk():
            if card.tag != 'a' or not card.has('se-matchcenter-matches__match'):
                continue
            url = card.attrs.get('href', '')
            if url.startswith('/'):
                url = BASE + url
            parsed = urlsplit(url)
            identifier = re.search(r'/football/.*/match-[\w-]+-(\d+)/?$', parsed.path)
            if (parsed.scheme != 'https' or parsed.netloc != 'www.sport-express.net'
                    or not identifier or parsed.query or parsed.fragment):
                raise FootballError('invalid_match_url')
            names = [text(node) for node in card.walk()
                     if node.has('se-matchcenter-matches__match-team__name')]
            clock = text(card.find('se-matchcenter-matches__match-date'))
            label = text(card.find('se-matchcenter-matches__match-status'))
            score_text = text(card.find('se-matchcenter-matches__match-score'))
            if len(names) != 2 or any(not name or len(name) > 80 for name in names):
                raise FootballError('invalid_match_teams')
            if not re.fullmatch(r'\d{2}:\d{2}', clock) or not label or len(label) > 80:
                raise FootballError('invalid_match_status')
            hour, minute = map(int, clock.split(':'))
            if hour > 23 or minute > 59:
                raise FootballError('invalid_match_time')
            kickoff = datetime(day.year, day.month, day.day, hour, minute, tzinfo=MOSCOW).timestamp()
            status = status_code(label)
            score = re.fullmatch(r'(\d{1,2})\s*:\s*(\d{1,2})(.*)', score_text)
            if score:
                home_score, away_score = map(int, score.group(1, 2))
                extra = score.group(3).strip()
                if max(home_score, away_score) > 30 or len(extra) > 80:
                    raise FootballError('invalid_score')
            elif re.fullmatch(r'-\s*:\s*-', score_text) and status in ('scheduled', 'paused', 'unknown'):
                home_score = away_score = None
                extra = ''
            else:
                raise FootballError('missing_score')
            # Some sites print 0:0 in previews; a scheduled match has no live score.
            if status == 'scheduled':
                home_score = away_score = None
                extra = ''
            item = Match(identifier[1], competition, *names, kickoff, status, label,
                         home_score, away_score, url, extra)
            if item.id in matches and matches[item.id] != item:
                raise FootballError('conflicting_match')
            matches[item.id] = item
    return sorted(matches.values(), key=lambda match: (match.kickoff, match.id))


def fetch_html(url):
    request = urllib.request.Request(url, headers={
        'User-Agent': 'volodymyr-bot/1.0 (+https://github.com/kol2000/volodymyr-bot)',
        'Accept': 'text/html', 'Cache-Control': 'no-cache, max-age=0', 'Pragma': 'no-cache',
    })
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            final = urlsplit(response.url)
            if final.scheme != 'https' or final.netloc != 'www.sport-express.net':
                raise FootballError('unexpected_redirect')
            if 'text/html' not in response.headers.get('Content-Type', '').lower():
                raise FootballError('unexpected_content_type')
            data = response.read(4_000_001)
            if len(data) > 4_000_000:
                raise FootballError('page_too_large')
            # A successful HTTP response can still be an old CDN snapshot.
            age = response.headers.get('Age', '0')
            if age.isdigit() and int(age) > 180:
                raise FootballError('stale_page')
            return data.decode(response.headers.get_content_charset() or 'utf-8')
    except urllib.error.HTTPError as error:
        raise FootballError(f'http_{error.code}') from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise FootballError('network_error') from None
    except (UnicodeError, LookupError):
        raise FootballError('invalid_encoding') from None


def parse_match_page(html, expected):
    """The match page's own scoreboard, never unrelated cards or historical games."""
    try:
        scripts = [node for node in Document(html).root.walk()
                   if node.tag == 'script' and node.attrs.get('id') == '__NEXT_DATA__']
        if len(scripts) != 1:
            raise ValueError()
        payload = ''.join(c for c in scripts[0].children if isinstance(c, str))
        components = json.loads(payload)['props']['pageProps']['vm']['components']
        board = components['scoreboard']
        row = board['match']
        if (str(row['id']) != expected.id or row['homeTeam']['name'] != expected.home
                or row['guestTeam']['name'] != expected.away
                or row['competition']['name'].casefold() not in
                ('чемпионат россии. премьер-лига', 'кубок россии', 'fonbet кубок россии', 'фонбет кубок россии')):
            raise ValueError()
        # This source puts Moscow wall time in a string ending in Z. Validate the
        # displayed local clock against discovery; do not apply a second UTC offset.
        wall = datetime.fromisoformat(row['date'].replace('Z', '+00:00')).replace(tzinfo=MOSCOW)
        if abs(wall.timestamp() - expected.kickoff) > 60:
            raise ValueError()
        label = row['status']['name']
        if not isinstance(label, str) or not label or len(label) > 80:
            raise ValueError()
        code = row['status']['code']
        status = {'finished': FINISHED, 'not-started': 'scheduled', 'delayed': 'paused',
                  'interrupt': 'paused', 'voided': 'paused', 'penalties': 'penalties'}.get(code, status_code(label))
        score = row.get('score') or {}
        home, away = score.get('homeScore'), score.get('guestScore')
        if status == 'scheduled':
            home = away = None
        elif any(type(n) is not int or not 0 <= n <= 30 for n in (home, away)):
            raise ValueError()
        extra = ''
        penalties = score.get('penalties')
        if penalties:
            a, b = penalties['homeScore'], penalties['guestScore']
            if any(type(n) is not int or not 0 <= n <= 50 for n in (a, b)):
                raise ValueError()
            extra = f'пен. {a}:{b}'
        return replace(expected, status=status, label=label, home_score=home, away_score=away,
                       extra=extra, goals=parse_goals(components.get('translation')))
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise FootballError('invalid_match_page') from None


def parse_goals(translation):
    """Only structured scoring events in this match's broadcast, not prose guesses."""
    if not isinstance(translation, dict) or not isinstance(translation.get('events'), list):
        return ()
    removed = translation.get('deleteEventIds') or []
    if not isinstance(removed, list):
        return ()
    goals = []
    for row in translation['events'][:5000]:
        try:
            if (row.get('kind') != 'event' or row.get('type') not in
                    ('goal', 'own-goal', 'penalty', 'penalty-goal')
                    or row.get('isPenaltySeries') is True or row.get('id') in removed):
                continue
            score = re.fullmatch(r'(\d{1,2})\s*:\s*(\d{1,2})', row['score'])
            if not score or any(int(n) > 30 for n in score.groups()):
                continue
            minute, bonus = row['time'], row.get('bonusTime')
            if bonus is None:
                bonus = 0
            if (type(minute) is not int or not 1 <= minute <= 120
                    or type(bonus) is not int or not 0 <= bonus <= 30):
                continue
            player = row['player']
            name = ' '.join(((player.get('firstName') or '') + ' ' + player['lastName']).split())
            html = row.get('text') or ''
            if not name or len(name) > 120 or not isinstance(html, str) or len(html) > 8000:
                continue
            description = re.sub(r'\s+([.,!?;:])', r'\1', text(Document(html).root))
            # Incomplete events remain pending, allowing a later poll to supply details.
            if not description:
                continue
            if len(description) > 600:
                description = description[:597].rsplit(' ', 1)[0] + '…'
            goals.append(Goal(str(row['id']), tuple(int(n) for n in score.groups()),
                              str(minute) + (f'+{bonus}' if bonus else '') + '′',
                              name, row['type'], description))
        except (KeyError, TypeError, AttributeError, ValueError, FootballError):
            continue
    return tuple(goals)


def goals_between(match, before, after=None):
    """A complete, unambiguous one-goal-at-a-time path between two confirmed scores."""
    after = after or [match.home_score, match.away_score]
    if not before or None in before or None in after or any(b > a for b, a in zip(before, after)):
        return ()
    current, target, found = tuple(before), tuple(after), []
    while current != target:
        choices = {}
        for goal in match.goals:
            if (all(c <= g <= t for c, g, t in zip(current, goal.score, target))
                    and sum(goal.score) == sum(current) + 1):
                if goal.id in choices and choices[goal.id] != goal:
                    return ()
                choices[goal.id] = goal
        if len(choices) != 1:
            return ()
        goal = next(iter(choices.values()))
        found.append(goal)
        current = goal.score
    return tuple(found)


def announced_score(previous):
    if not previous:
        return None
    if 'announced_score' in previous:
        return previous['announced_score']
    # Migrate outstanding descriptions from the earlier two-message version.
    if previous.get('pending_goals'):
        return previous['pending_goals'][0]['before']
    if previous.get('status') == 'scheduled' and not already_started(previous):
        return [0, 0]
    return previous.get('score')


def goal_updates(previous, match, now):
    """Reserve late descriptions with the score state, so restarts cannot replay them."""
    before = previous.get('score') if previous else None
    after = [match.home_score, match.away_score]
    if previous and previous.get('status') == 'scheduled' and not already_started(previous):
        before = [0, 0]
    if not before or None in before or None in after:
        return (), []
    # A parser fix or a late source update can supply details after the pending
    # range expired. Recover only the complete, still-valid unannounced chain in
    # this match's live window. Reserving announced_score before sending prevents
    # restart/timeout duplicates; baseline scores never create historical goals.
    published = announced_score(previous)
    if (published != after and match.status in ACTIVE | {FINISHED}
            and 0 <= now - match.kickoff < 6 * 3600):
        recovered = goals_between(match, published)
        if recovered:
            return recovered, []
    # A score correction invalidates outstanding goal descriptions (VAR, source rollback).
    if any(a < b for b, a in zip(before, after)):
        published = announced_score(previous)
        if published and None not in published and after != published and all(a >= p for a, p in zip(after, published)):
            return goal_updates(dict(previous, score=published, pending_goals=[]), match, now)
        return (), []
    pending = list(previous.get('pending_goals', []))
    if before != after:
        pending.append({'before': before, 'after': after, 'created': now})
    ready, remaining, valid = [], [], []
    for item in pending:
        if now - item['created'] > 600:
            LOG.warning('Подробности гола не появились за 10 минут: матч=%s; счет=%s', match.id, item['after'])
            continue
        valid.append(item)
        goals = goals_between(match, item['before'], item['after'])
        if goals:
            ready.extend(goals)
        else:
            remaining.append(item)
    # Hold the entire unsent sequence until every goal has details. Otherwise a
    # card for an earlier goal would expose a newer score without its description.
    return ((), valid) if remaining else (tuple(ready), [])


class Scoreboard:
    def __init__(self, fetch=fetch_html, clock=time.time, match_fetch=fetch_html):
        self.fetch, self.clock, self.match_fetch = fetch, clock, match_fetch
        self.cache = {}
        self.discovery = {}
        self.final = {}
        self.final_checked = {}
        self.lock = threading.Lock()
        self.requests = 0
        self.last_success = 0
        self.last_error = ''

    def day(self, day):
        with self.lock:
            now = self.clock()
            saved = self.cache.get(day)
            if saved and now - saved[0] < CACHE_SECONDS:
                if isinstance(saved[1], FootballError):
                    raise saved[1]
                return saved[1], saved[2]
            self.requests += 1
            try:
                discovery = self.discovery.get(day)
                if not discovery or now - discovery[0] >= IDLE_INTERVAL:
                    html = self.fetch(BASE + '/live/football/' + day.strftime('%d-%m-%Y') + '/')
                    discovery = (self.clock(), parse_page(html, day))
                    self.discovery[day] = discovery
                matches = list(discovery[1])
                checked = discovery[0]
                if self.match_fetch:
                    candidates = [m for m in matches if near_match(m, now) and m.id not in self.final]
                    def refresh(match):
                        started = time.monotonic()
                        # The site's upstream cache has served a pre-match/early
                        # score for many minutes despite no-cache headers and a
                        # fresh HTTP Date. A unique request key gives us the current
                        # scoreboard (verified on CSKA–Rodina: stale 0:0 vs 2:0).
                        url = match.url + '/?_=' + str(time.time_ns())
                        result = parse_match_page(self.match_fetch(url), match)
                        LOG.info('Футбол: страница матча=%s; статус=%s; счет=%s:%s; получено=%s; запрос=%.3f сек.',
                                 match.id, result.status, result.home_score, result.away_score,
                                 datetime.fromtimestamp(self.clock(), MOSCOW).isoformat(), time.monotonic() - started)
                        return result
                    with ThreadPoolExecutor(max_workers=4) as executor:
                        refreshed = list(executor.map(refresh, candidates))
                    updates = {m.id: m for m in refreshed}
                    complete = [m for m in refreshed if m.status == FINISHED and
                                len(goals_between(m, [0, 0])) == m.home_score + m.away_score]
                    self.final.update({m.id: m for m in complete})
                    self.final_checked.update({m.id: self.clock() for m in complete})
                    matches = [self.final.get(m.id, updates.get(m.id, m)) for m in matches]
                    checked = self.clock() if refreshed else max([checked] + [self.final_checked.get(m.id, 0) for m in matches])
            except FootballError as error:
                self.last_error = str(error)
                self.cache[day] = (now, error)
                raise
            self.last_success, self.last_error = checked, ''
            self.cache[day] = (self.clock(), matches, checked)
            for old in sorted(self.cache)[:-8]:
                del self.cache[old]
                self.discovery.pop(old, None)
            self.final = {key: m for key, m in self.final.items() if m.kickoff >= now - 2 * 86400}
            self.final_checked = {key: stamp for key, stamp in self.final_checked.items() if key in self.final}
            return matches, self.last_success


def football_request(value, command='', addressed=False, now=None):
    if command and command not in COMMANDS | {'/check', '/bubus'}:
        return None
    if command in ('/football_videos_on', '/football_videos_off'):
        return dict(kind='football_video_switch', enabled=command.endswith('_on'))
    if command == '/football_videos_status':
        return dict(kind='football_video_status')
    body = value.strip()
    if command == '/check':
        body = body.split(maxsplit=1)[1] if len(body.split(maxsplit=1)) > 1 else ''
        addressed = True
    elif command == '/bubus':
        # Bot.handle already removed this command from the argument.
        addressed = True
    if command in COMMANDS:
        body = body.split(maxsplit=1)[1] if len(body.split(maxsplit=1)) > 1 else ''
    else:
        nickname = re.match(r'^(?:володька|володько|бубус|бубуська)[\s,:!]+', body, re.I)
        if nickname:
            body, addressed = body[nickname.end():], True
        if not addressed:
            return None
        body = re.sub(r'^(?:проверь|перепроверь|скажи|посмотри)\b[\s,:]+', '', body, flags=re.I)
        # Natural schedule questions use the same dated scoreboard as /football.
        schedule = re.match(
            r'^(?:(?:какой|какие)\s+(?:(сегодня|завтра|вчера)\s+)?'
            r'(?:футбол|(?:футбольные\s+)?матчи)|'
            r'(?:что|шо)\s+(?:(сегодня|завтра|вчера)\s+)?(?:там\s+)?(?:по|из)\s+футбол[ау]|'
            r'(?:расписание|список|календарь)\s+(?:футбола|(?:футбольных\s+)?матчей))\b(.*)$',
            body, re.I)
        if schedule and re.search(r'\b(?:лучше|купить|выбрать|означает|называется|нравится|любишь|правила)\b', schedule[3], re.I):
            return None
        if schedule:
            tail = re.sub(r'\b(?:будет|будут|есть|идут|у\s+нас)\b', '', schedule[3], flags=re.I)
            body = 'футбол ' + (schedule[1] or schedule[2] or '') + ' ' + tail
        match = re.match(r'^(?:какой\s+сч[её]т|сч[её]т(?:\s+матч[аей]+)?|футбол|'
                         r'что\s+там\s+футбол|как\s+игра(?:ет|ют)|'
                         r'кто\s+играет(?:\s+в\s+футбол)?|результаты\s+матчей|'
                         r'что\s+с\s+футболом)\b[\s,:!?]*(.*)$', body, re.I)
        if match:
            body = match[1]
        else:
            # Keep dates and team names, removing only the recognized question.
            # These requests must use the scoreboard, never offline generation.
            playing = r'\bигра(?:ет|ют)\b'
            match_word = r'\bматч(?:и)?\b'
            time_question = re.match(r'^(?:во\s+сколько|когда)\b', body, re.I)
            opponent_question = re.match(r'^(?:с\s+кем|против\s+кого)\b',body,re.I)
            yes_no = re.match(r'^игра(?:ет|ют)\s+ли\b', body, re.I)
            dated_play = (re.search(playing, body, re.I) and
                          re.search(r'\b(?:сегодня|завтра|вчера)\b|\d{1,2}\.\d{1,2}', body, re.I))
            if not (((time_question or opponent_question) and re.search(f'{playing}|{match_word}', body, re.I))
                    or yes_no or dated_play):
                return None
            body = re.sub(r'\b(?:во\s+сколько|когда|играет|играют|ли|кто|матч|матчи|'
                          r'будет|будут|начнется|начнётся|начинается)\b', '', body, flags=re.I)
        body = re.sub(r'\b(?:и\s+)?(?:с\s+кем|против\s+кого)\b','',body,flags=re.I)
    if command in ('/football_on', '/football_off'):
        return {'kind': 'football_switch', 'enabled': command == '/football_on'}
    if command == '/football_status':
        return {'kind': 'football_status'}
    day = datetime.fromtimestamp(time.time() if now is None else now, MOSCOW).date()
    body = body.strip(' ,.!?')
    dates = re.findall(r'(?<!\w)(\d{1,2}\.\d{1,2}(?:\.\d{4})?)(?!\w)', body)
    relative = re.findall(r'\b(сегодня|завтра|вчера)\b', body, re.I)
    if len(dates) + len(relative) > 1:
        return {'kind': 'football_invalid'}
    if dates:
        try:
            parts = list(map(int, dates[0].split('.')))
            day = day.replace(year=parts[2] if len(parts) == 3 else day.year, month=parts[1], day=parts[0])
        except ValueError:
            return {'kind': 'football_invalid'}
        body = body.replace(dates[0], '')
    elif relative:
        day += timedelta(days={'сегодня': 0, 'завтра': 1, 'вчера': -1}[relative[0].lower()])
        body = re.sub(r'\b(?:сегодня|завтра|вчера)\b', '', body, flags=re.I)
    body = re.sub(r'\b(?:в|у|матче|матча|игры|играет|покажи|сейчас)\b', '', body, flags=re.I)
    if len(body) > 100:
        return {'kind': 'football_invalid'}
    return {'kind': 'football', 'day': day.isoformat(), 'filter': ' '.join(body.split()).strip(' ,.!?')}


def football_followup(value):
    body=value.casefold().strip(' .!?,')
    body=re.sub(r'\s+(?:же|блин|сук|сука)$','',body).strip()
    body=re.sub(r'^(?:(?:а|ну|так|и|это|ето)\s+){0,3}','',body)
    return body if body in ('когда','во сколько','с кем','против кого','сегодня','завтра','вчера') else None


def football_correction(value, dialogue, now=None):
    """Recheck the original football question; a user's correction is not evidence."""
    correction = re.match(r'^(?:(?:вот\s+)?(?:ти|ты)\s+)?(?:вот\s+)?'
                          r'(?:пиздабол|ошиб(?:ся|ка)|вр[её]ш[ь]?|неправильно|неверно|'
                          r'перепроверь|проверь\s+е(?:щ[её]|що)\s+раз)\b', value.strip(), re.I)
    followup=football_followup(value)
    if not correction and not followup:
        return None
    # Only the immediately preceding human turn belongs to this correction.
    # Do not revive an old football topic through an unrelated question.
    date_override=followup if followup in ('сегодня','завтра','вчера') else None
    for row in reversed(dialogue):
        if not row['human']:
            continue
        previous=row['text']
        command = previous.split(maxsplit=1)[0].lower().split('@')[0] if previous.startswith('/') else ''
        if command == '/bubus':
            previous = previous.split(maxsplit=1)[1] if len(previous.split(maxsplit=1)) > 1 else ''
        request=football_request(previous,command,addressed=True,now=now)
        if request and request['kind']=='football':
            if date_override:
                request['day']=football_request('/football '+date_override,'/football',now=now)['day']
            return request
        previous_followup=football_followup(previous)
        if not previous_followup:
            return None
        if date_override is None and previous_followup in ('сегодня','завтра','вчера'):
            date_override=previous_followup
    return None


def normalize(value):
    return ' '.join(re.findall(r'\w+', value.casefold().replace('ё', 'е')))


def select_matches(matches, query):
    matches = [match for match in matches if not excluded_competition(match.competition)]
    # Preserve the requested competition, but accept its grammatical forms.
    # In particular, "на матч кубка" must match FNK's "Кубок России".
    def search_words(value):
        forms = {'кубка': 'кубок', 'кубке': 'кубок', 'кубку': 'кубок',
                 'кубком': 'кубок', 'тоттенхем': 'тоттенхэм', 'фулхем': 'фулхэм',
                 'тотенхем': 'тоттенхэм', 'тотенхэм': 'тоттенхэм'}
        return [forms.get(word, word) for word in normalize(value).split()]
    for alias,team in {'мю':'манчестер юнайтед','манчестер юнайтед':'манчестер юнайтед','шахта':'шахтер'}.items():
        query=re.sub(r'(?<!\w)'+re.escape(alias)+r'(?!\w)',team,query,flags=re.I)
    terms = search_words(query)
    if not terms:
        return matches
    terms = [word for word in terms if word not in ('и', 'против', 'vs')]
    return [match for match in matches if all(word in search_words(
        f'{match.home} {match.away} {match.competition}') for word in terms)]


def match_line(match, show_status=True):
    teams = f'{escape(match.home)} — {escape(match.away)}'
    if match.status == 'scheduled':
        clock = datetime.fromtimestamp(match.kickoff, MOSCOW).strftime('%H:%M')
        return f'🕒 <b>{teams}</b>\nНачало: {clock} МСК · матч ещё не начался'
    score = (f'{match.home_score}:{match.away_score}'
             if match.home_score is not None and match.away_score is not None else 'счет не подтверждён')
    extra = f' {escape(match.extra)}' if match.extra else ''
    return f'<b>{teams} · {score}</b>{extra}' + (f'\n{escape(match.label)}' if show_status else '')


def scoreboard_text(matches, day, checked, query='', goal_links=None):
    selected = select_matches(matches, query)
    lines = [f'⚽ <b>Матчи дня · {day.strftime("%d.%m.%Y")}</b>']
    if not selected:
        lines.append(f'По запросу «{escape(query)}» на эту дату в доступной выборке подходящих матчей нет.' if query
                     else 'В доступной выборке нет матчей на эту дату.')
    from prediction_buttons import decorate
    stamp = datetime.fromtimestamp(checked, MOSCOW).strftime('%H:%M:%S МСК')
    source = ' + '.join(dict.fromkeys(m.source for m in selected)) if selected else 'Футбол на Куличках'
    footer=f'\n<i>Источник: {escape(source)} · проверено {stamp}</i>'
    groups=[];blocks=[];shown=[]
    for match in selected:
        line=f'\n{escape(match.competition)}\n{match_line(match)}'
        if match.status=='finished' and (goal_links or {}).get(match.id):line+='\n'+goal_links[match.id]
        size=len(('\n'.join(lines+blocks+[line,footer])).encode('utf-16-le'))//2
        if blocks and (len(shown)>=12 or size>3400):
            groups.append((blocks,shown));blocks=[];shown=[]
        blocks.append(line);shown.append(match)
    groups.append((blocks,shown))
    pages=[]
    for index,(blocks,shown) in enumerate(groups,1):
        heading=lines.copy()
        if len(groups)>1:heading[0]+=f' · {index}/{len(groups)}'
        pages.append(decorate(HTMLMessage('\n'.join(heading+blocks+[footer])),shown,day))
    answer=pages[0];answer.continuations=pages[1:]
    return answer



def changes(previous, match, now):
    """State changes, never inferred clock transitions or invented goal scorers."""
    if match.status == 'unknown':
        return []
    if previous is None:
        return [('live', '⚽ Матч сейчас идёт')] if match.status in ACTIVE - {'break'} and now - match.kickoff < 6 * 3600 else []
    old_status, old_score = previous.get('status'), previous.get('score')
    current = [match.home_score, match.away_score]
    events = []
    if (match.status in ACTIVE and old_status in ('scheduled', 'paused', 'unknown')
            and (old_status == 'paused' or not already_started(previous))):
        events.append(('start', '⚽ Матч начался' if old_status == 'scheduled' else '⚽ Матч продолжается'))
    if old_score != current and None not in current and old_score and None not in old_score:
        if match.status in ACTIVE or (match.status == FINISHED and old_status in ACTIVE):
            events.append(('score', '⚽ Счет изменился'))
    if match.status == 'penalties' and old_status != 'penalties':
        events.append(('penalties', '🥅 Серия пенальти'))
    if match.status == FINISHED and old_status != FINISHED and now - match.kickoff < 6 * 3600:
        events.append(('finish', '🏁 Матч завершён'))
    if match.status == 'paused' and old_status != 'paused':
        events.append(('paused', '📌 Статус матча изменился'))
    if match.extra != previous.get('extra', '') and match.status in ACTIVE and not events:
        events.append(('score', '⚽ Данные счета обновились'))
    # If score and period change arrived in one poll, send one combined card.
    if len(events) > 1:
        return [(events[-1][0], ' · '.join(title for _, title in events))]
    return events


def already_started(previous):
    """Infer the marker for installations predating the persistent start flag."""
    if not previous:
        return False
    return bool(previous.get('started') or previous.get('status') in ACTIVE | {FINISHED}
            or (previous.get('status') == 'paused' and previous.get('score')
                and None not in previous['score']))


def remembered_state(previous, match, checked):
    started = bool(already_started(previous) or match.status in ACTIVE | {FINISHED})
    # An observed live match cannot become an unstarted preview again. Preserve
    # its confirmed score as well, so the next goal is compared with that score.
    if already_started(previous) and match.status in ('scheduled', 'unknown'):
        return dict(previous, started=True)
    return dict(match.state(), checked=checked, started=started,
                break_announced=bool(previous and previous.get('break_announced')))


def event_text(match, event, checked, goals=()):
    kind, title = event
    stamp = datetime.fromtimestamp(checked, MOSCOW).strftime('%H:%M:%S МСК')
    header = f'<b>{escape(title)}</b>\n{escape(match.competition)}\n{match_line(match, show_status=not (kind == 'score' or goals))}\n'
    footer = (f'\n<i><a href="{escape(match.url, quote=True)}">'
              f'{escape(match.source)}</a> · проверено {stamp}</i>')
    units = lambda value: len(value.encode('utf-16-le')) // 2
    budget = min(2800, 3800 - units(header + footer))
    details = ''
    for index, goal in enumerate(goals):
        label = {'own-goal': 'Автогол', 'penalty': 'Гол с пенальти',
                 'penalty-goal': 'Гол с пенальти'}.get(goal.kind, 'Гол')
        description = goal.description
        while len(escape(description)) > 1400:
            description = description[:len(description) // 2].rstrip() + '…'
        line = (f'\n<b>{escape(goal.minute)} · {label} · {goal.score[0]}:{goal.score[1]}</b>\n'
                f'{escape(goal.player)}\n{escape(description)}\n')
        if units(details + line) > budget:
            details += f'\nЕщё голов в трансляции: {len(goals) - index}.\n'
            break
        details += line
    return HTMLMessage(header + details + footer)


class Football:
    def __init__(self, store, source=None, clock=time.time):
        if source is None:
            from soccer365_football import SupplementedScoreboard
            source = SupplementedScoreboard(store, clock=clock)

            import os
            if os.environ.get(
                'BUBUS_SPORTS_FALLBACK', '1'
            ).strip().lower() in ('1', 'true', 'yes', 'on'):
                from sports_scoreboard import SportsScoreboard
                source = SportsScoreboard(
                    store, source, clock=clock
                )
        self.store, self.source, self.clock = store, source, clock
        self.lock = threading.Lock()
        self.first_poll = True

    def enabled(self):
        return bool(self.store.get(PREFIX + 'enabled', False))

    def answer(self, request, chat_id):
        kind = request['kind']
        if kind == 'football_invalid':
            return 'укажи одну дату например /football сегодня или /football 09.10 Ростов'
        target = self.store.get('chat_id')
        if kind == 'football_switch' and not request['enabled']:
            with self.lock:
                self.store.set(PREFIX + 'enabled', False)
            return 'Футбольные уведомления выключены. /football продолжает показывать счета по запросу.'
        if kind == 'football_status':
            stamp = self.store.get(PREFIX + 'success', 0)
            last = datetime.fromtimestamp(stamp, MOSCOW).strftime('%d.%m %H:%M:%S МСК') if stamp else 'ещё нет'
            reason = self.store.get(PREFIX + 'error', '') or 'нет'
            return ('Футбол: ' + ('включён' if self.enabled() else 'выключен') + '\n'
                    f'Источник: {getattr(self.source, "name", "Спорт-Экспресс")}; выбранные матчи дня\n'
                    'Первая лига России полностью исключена.\n'
                    f'Последняя проверка: {last}\nПоследняя ошибка: {reason}\n'
                    'Текущие матчи: прямые страницы каждые 20 секунд; кэш 10 секунд.\n'
                    'Расписание: каждые 5 минут; перед стартом ожидание сокращается.\n'
                    'Время «проверено» — получение данных, не публикация события сайтом.')
        now = self.clock()
        day = datetime.fromtimestamp(now, MOSCOW).date()
        if kind == 'football_switch' and not target:
            return 'Сначала подключи группу командой /bubus, затем /football_on.'
        if kind == 'football':
            day = datetime.strptime(request['day'], '%Y-%m-%d').date()
        rows = request.get('forecast_rows')
        if kind == 'football' and rows is None:
            from forecast_service import JOURNAL
            from forecast_report_selection import select
            rows = select(JOURNAL)
        try:
            matches, checked = self.source.day(day)
        except FootballError:
            if kind != 'football' or not rows:
                raise
            matches, checked = [], now
            if not any(datetime.fromtimestamp(r['kickoff'], MOSCOW).date() == day
                       for r in rows):
                raise
        matches = [match for match in matches if not excluded_competition(match.competition)]
        self.store.set(PREFIX + 'success', checked)
        self.store.set(PREFIX + 'error', '')
        if kind == 'football_switch':
            # Establish a baseline before enabling: no replay of earlier results.
            with self.lock:
                if target != self.store.get('chat_id'):
                    raise FootballError('chat_changed')
                if not self.enabled():
                    previous = self.store.get(PREFIX + f'seen:{target}', {})
                    self.store.set(PREFIX + f'seen:{target}',
                                   {m.id: remembered_state(previous.get(m.id), m, checked) for m in matches})
                self.store.set(PREFIX + 'enabled', True)
                self.store.set(PREFIX + 'next_poll', 0)
            schedule=scoreboard_text(matches, day, checked)
            answer=HTMLMessage('⚽ <b>Уведомления включены в подключённой группе</b>\n'
                               'Начало, изменение счета, перерыв и финал.\n'
                               'Основной источник — ФНК. Дополнения из Sports.ru и Soccer365. /football_off — выключить.\n\n'
                               + schedule)
            answer.__dict__.update(schedule.__dict__)
            return answer
        if kind == 'football':
            from forecast_reserve import complete_schedule
            matches = complete_schedule(matches, day, rows, now)
        from prediction_buttons import completed_goal_links
        answer = scoreboard_text(matches, day, checked, request.get('filter', ''),
                                 completed_goal_links(self.store, chat_id, matches))
        if rows:
            from sports_identity import bind_forecast_buttons
            bind_forecast_buttons(answer, matches, rows)
        return answer

    def poll(self, send, allowed, on_goal=None, staged=None):
        """Single poll; state reserved before send, including uncertain Telegram sends."""
        now = self.clock()
        chat_id = self.store.get('chat_id')
        if not self.enabled() or not chat_id or not allowed(chat_id):
            return
        if now < self.store.get('blocked_until', 0):
            return
        if not self.first_poll and now < self.store.get(PREFIX + 'next_poll', 0):
            return
        self.first_poll = False
        day = datetime.fromtimestamp(now, MOSCOW).date()
        seen = self.store.get(PREFIX + f'seen:{chat_id}', {})
        if getattr(self.source, 'name', '') == 'Футбол на Куличках':
            current = {key: row for key, row in seen.items() if key.startswith('fnk:')}
            if len(current) != len(seen):
                self.store.set(PREFIX + f'seen:{chat_id}', current)
            seen = current
        days = [day]
        if staged is not None:
            self.source.follow_updates = True
        if any((row.get('status') in ACTIVE | {'scheduled'} or staged is not None and row.get('status') == FINISHED) and 0 <= now - row.get('kickoff', 0) < 6 * 3600
               and datetime.fromtimestamp(row['kickoff'], MOSCOW).date() < day for row in seen.values()):
            days.insert(0, day - timedelta(days=1))
        if (
            getattr(self.source, 'follow_previous_day', False)
            and datetime.fromtimestamp(now, MOSCOW).hour < 6
        ):
            yesterday = day - timedelta(days=1)

            if yesterday not in days:
                days.insert(0, yesterday)

        snapshots = []
        errors = []
        successful_days = 0
        for requested_day in days:
            try:
                items, checked = self.source.day(requested_day)
                snapshots.extend((match, match.checked or checked) for match in items if not excluded_competition(match.competition))
                self.store.set(PREFIX + 'success', checked)
                successful_days += 1
                if getattr(self.source, 'last_error', ''):
                    errors.append(str(requested_day) + ': ' + self.source.last_error)
            except FootballError as error:
                errors.append(str(requested_day) + ': ' + str(error))
                LOG.warning('Футбольный источник недоступен: дата=%s; причина=%s', requested_day, error)
        self.store.set(PREFIX + 'error', '; '.join(errors))
        if not successful_days:
            self.store.set(PREFIX + 'next_poll', now + 30)
            return
        active = any(match.status in ACTIVE or (match.status in ('scheduled', 'paused', 'unknown')
                     and near_match(match, now)) for match, _ in snapshots)
        interval = LIVE_INTERVAL if active else IDLE_INTERVAL
        if staged is not None and any(m.status == FINISHED and 0 <= now-m.kickoff < 6*3600 for m, _ in snapshots):
            interval = LIVE_INTERVAL
        if errors:
            interval = min(interval, LIVE_INTERVAL)
        # An idle check must not sleep through the next match's warm-up window.
        upcoming = [match.kickoff - 15 * 60 - now for match, _ in snapshots
                    if match.status == 'scheduled' and match.kickoff - 15 * 60 > now]
        if upcoming:
            interval = min(interval, max(1, min(upcoming)))
        self.store.set(PREFIX + 'next_poll', now + interval)
        LOG.info('Футбольная проверка: матчей=%s; интервал=%s сек.', len(snapshots), interval)
        for match, checked in snapshots:
            with self.lock:
                if not self.enabled() or chat_id != self.store.get('chat_id') or not allowed(chat_id):
                    return
                if self.clock() < self.store.get('blocked_until', 0):
                    return
                latest = self.store.get(PREFIX + f'seen:{chat_id}', {})
                previous = latest.get(match.id)
                if previous and previous.get('checked', 0) > checked:
                    continue
                if staged is not None:
                    if previous and previous.get('status') == FINISHED and match.status != FINISHED:
                        continue
                    if already_started(previous) and match.status in ('scheduled', 'unknown'):
                        continue
                    staged.observe(chat_id, previous, match, checked, send, allowed)
                    continue
                # A source can briefly regress a final status to live. Never replay it.
                if (previous and previous.get('status') == FINISHED and not previous.get('pending_goals')
                        and (announced_score(previous) == previous.get('score')
                             or not 0 <= now - match.kickoff < 6 * 3600)):
                    continue
                if previous and previous.get('status') == FINISHED and match.status != FINISHED:
                    continue
                if already_started(previous) and match.status in ('scheduled', 'unknown'):
                    LOG.warning('Футбольный откат статуса пропущен: матч=%s; сохранено=%s; получено=%s',
                                match.id, previous.get('status'), match.status)
                    continue
                events = [] if previous and previous.get('status') == FINISHED else changes(previous, match, now)
                goals, pending = goal_updates(previous, match, now)
                published = announced_score(previous)
                current = [match.home_score, match.away_score]
                if current == published and previous and previous.get('score') != current and not goals:
                    # An unsent provisional goal disappeared. Do not announce a
                    # rollback to the score the chat already knows.
                    events = [(kind, title.replace('⚽ Счет изменился · ', ''))
                              for kind, title in events if kind != 'score']
                if pending:
                    self.store.set(PREFIX + 'next_poll', min(self.store.get(PREFIX + 'next_poll'), now + LIVE_INTERVAL))
                    # No score-only placeholder or period card exposing an
                    # undescribed goal. State is still saved for the next poll.
                    events = []
                if goals and not events:
                    title = '⚽ Счет изменился'
                    kind = 'score'
                    if match.status == FINISHED:
                        kind, title = 'finish', title + ' · 🏁 Матч завершён'
                    events = [(kind, title)]
                latest[match.id] = dict(remembered_state(previous, match, checked), pending_goals=pending,
                                       announced_score=current if events or previous is None else published)
                if any('⏸ Перерыв' in title for _, title in events):
                    # Reserve the period notification before Telegram accepts it;
                    # preserve it across live/break fluctuations and restarts.
                    latest[match.id]['break_announced'] = True
                latest = {key: row for key, row in latest.items() if row.get('kickoff', 0) >= now - 2 * 86400}
                self.store.set(PREFIX + f'seen:{chat_id}', latest)
                if events:
                    # Lock serializes /football_off with the send and state reservation.
                    LOG.info('Футбольное событие: матч=%s; событие=%s; получено=%s; до отправки=%.3f сек.',
                             match.id, events[0][0], datetime.fromtimestamp(checked, MOSCOW).isoformat(),
                             max(0, self.clock() - checked))
                    message = event_text(match, events[0], checked, goals)
                    sent = send(chat_id, message)
                    if goals and on_goal and isinstance(sent, dict) and type(sent.get('message_id')) is int:
                        on_goal(chat_id, match, goals, sent['message_id'], message)


def error_reply():
    return 'счет сечас не подтверждён источник недоступен попробуй /football позже'

