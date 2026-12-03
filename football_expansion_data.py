"""Bounded public historical sources for the three expansion models.

Raw responses are immutable and content addressed. Only explicitly completed
90-minute ESPN games enter training; extra time/awarded/abandoned games do not.
Russian Cup archives use the no-extra-time format introduced in 2022/23.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import re
import urllib.request

ROOT = Path(__file__).resolve().parent / 'state/football_expansion/specialized_v1'
NATIONAL_LEAGUES = ('uefa.nations', 'uefa.euro', 'uefa.euroq', 'fifa.world',
                    'fifa.worldq.uefa', 'fifa.worldq.conmebol', 'fifa.worldq.concacaf',
                    'fifa.worldq.afc', 'fifa.worldq.caf', 'fifa.friendly',
                    'conmebol.america', 'concacaf.gold', 'caf.nations', 'afc.asian.cup')


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()


def immutable(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open('xb') as f:
            f.write(raw)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ValueError('Immutable source conflict')


def fetch(url, root=ROOT):
    if not (url.startswith('https://site.api.espn.com/apis/site/v2/sports/soccer/')
            or re.fullmatch(r'https://football\.kulichki\.net/ruscup/20\d\d/(?:matches/[\w.-]+)?', url)):
        raise ValueError('Source outside allowlist')
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Bubus-research/1.0'}), timeout=30) as r:
        raw = r.read(12_000_001)
    if len(raw) > 12_000_000:
        raise ValueError('Source too large')
    digest = hashlib.sha256(raw).hexdigest()
    immutable(root / 'raw' / digest, raw)
    return raw, dict(url=url, sha256=digest, checked=datetime.now(timezone.utc).isoformat())


def espn_rows(data, family, source):
    events = data.get('events', [])
    if len(events) >= 1000:
        raise ValueError('Potential truncated ESPN history')
    rows = []
    for event in events:
        for game in event.get('competitions', []):
            status = game.get('status', event.get('status', {}))
            if status.get('type', {}).get('name') != 'STATUS_FULL_TIME' or status.get('period') != 2:
                continue
            teams = {t['homeAway']: t for t in game.get('competitors', [])}
            if set(teams) != {'home', 'away'}:
                raise ValueError('Invalid competitor roles')
            score = [int(teams[k]['score']) for k in ('home', 'away')]
            if any(not 0 <= n <= 30 for n in score):
                raise ValueError('Invalid score')
            rows.append(dict(family=family, date=event['date'][:10],
                home=teams['home']['team']['displayName'], away=teams['away']['team']['displayName'],
                score=score, neutral=game.get('neutralSite', False), source=source,
                source_id='espn:' + event['id'], score_basis='explicit_FT_period_2'))
    return rows


def plain(text):
    return re.sub(r'\s+', ' ', html.unescape(re.sub('<[^>]+>', ' ', text))).strip()


def cup_group_rows(text, season, source):
    # Each dated cell is one game, unlike the aggregate two-legged knockout rows.
    if season < 2023:
        raise ValueError('Unsupported extra-time cup format')
    rows = []
    for cell in re.findall(r'<td\b[^>]*>(.*?)</td>', text, re.S | re.I):
        line = plain(cell)
        m = re.fullmatch(r'(\d{2})\.(\d{2})\s*-\s*\d{2}:\d{2}\.\s*(.+?)\s+-\s+(.+?)\s+-\s+(\d+):(\d+)(?:\s*\(пен\.\s*\d+:\d+\))?', line)
        if not m:
            continue
        day, month, home, away, h, a = m.groups()
        date = datetime(season - (int(month) >= 7), int(month), int(day)).date().isoformat()
        rows.append(dict(family='CUP', date=date, home=home, away=away,
            score=[int(h), int(a)], neutral=False, source=source,
            source_id=f'fnk:{date}:{home}:{away}', score_basis='russian_cup_no_extra_time_2022_onward'))
    return rows


def cup_report_row(text, source):
    title_match = re.search(r'<title[^>]*>(.*?)</title>', text, re.S | re.I)
    if not title_match:
        return []
    title = plain(title_match[1])
    m = re.search(r'Отчет о матче (.+?) - (.+?), (\d{1,2}) ([а-я]+) (20\d\d), Кубок России', title)
    if not m:
        return []
    home, away, day, month, year = m.groups()
    months = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
    date = datetime(int(year), months.index(month) + 1, int(day)).date().isoformat()
    if date < '2022-08-01':
        return []
    body = plain(text)
    score = re.search(re.escape(home) + r'\s*-\s*' + re.escape(away) + r'\s*-\s*(\d+):(\d+)\s*\(', body)
    if not score or re.search(r'техническ\w*\s+(?:побед|поражен)', body, re.I):
        return []
    return [dict(family='CUP', date=date, home=home, away=away,
        score=list(map(int, score.groups())), neutral='Суперфинал' in body[:6000],
        source=source, source_id=source['url'], score_basis='russian_cup_no_extra_time_2022_onward')]


def collect(root=ROOT, start=2018, end=None):
    end = end or datetime.now(timezone.utc).year
    tasks = [('UEL', f'https://site.api.espn.com/apis/site/v2/sports/soccer/uefa.europa/scoreboard?dates={y}&limit=1000')
             for y in range(start, end + 1)]
    tasks += [('NATIONAL', f'https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard?dates={y}&limit=1000')
              for league in NATIONAL_LEAGUES for y in range(start, end + 1)]
    tasks += [('CUP', f'https://football.kulichki.net/ruscup/{y}/') for y in range(2023, end + 2)]
    def load(task):
        family, url = task
        try:
            raw, source = fetch(url, root)
            if family == 'CUP':
                # The archive landing title and URL year can be stale. Use each
                # report's explicit full date instead of fabricating its year.
                links = re.findall(r'href=[\"\'](/ruscup/20\d\d/matches/[^\"\']+)[\"\']', raw.decode('cp1251'), re.I)
                rows = [dict(report_url='https://football.kulichki.net' + u) for u in sorted(set(links))]
            else:
                rows = espn_rows(json.loads(raw), family, source)
            return rows, None
        except (OSError, ValueError, KeyError) as e:
            return [], dict(url=url, error=type(e).__name__, http_status=getattr(e,'code',None))
    rows, errors = [], []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for found, error in pool.map(load, tasks):
            rows.extend(found)
            if error: errors.append(error)
    urls = sorted({r['report_url'] for r in rows if 'report_url' in r})
    rows = [r for r in rows if 'report_url' not in r]
    def report(url):
        try:
            raw, source = fetch(url, root)
            return cup_report_row(raw.decode('cp1251'), source), None
        except (OSError, ValueError, KeyError) as e:
            return [], dict(url=url, error=type(e).__name__, http_status=getattr(e,'code',None))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for found, error in pool.map(report, urls):
            rows.extend(found)
            if error: errors.append(error)
    unique = {}
    for row in rows:
        key = (row['family'], row['source_id'])
        if key in unique and unique[key]['score'] != row['score']:
            raise ValueError('Source score conflict')
        unique[key] = row
    rows = sorted(unique.values(), key=lambda r: (r['date'], r['family'], r['source_id']))
    if any(sum(r['family'] == f for r in rows) < 100 for f in ('UEL', 'CUP', 'NATIONAL')):
        counts = {f:sum(r['family']==f for r in rows) for f in ('UEL','CUP','NATIONAL')}
        statuses = sorted({e['http_status'] for e in errors if e.get('http_status') is not None})
        raise ValueError(f'Insufficient competition coverage: counts={counts}; HTTP={statuses}; '
                         f'failed_sources={len(errors)}; previous snapshot preserved')
    if (root/'latest').exists():
        old_key = (root/'latest').read_text(encoding='ascii').strip()
        if not re.fullmatch('[a-f0-9]{64}', old_key): raise ValueError('Invalid previous pointer')
        old = json.loads((root/'snapshots'/(old_key+'.json')).read_bytes())
        for family in ('UEL','CUP','NATIONAL'):
            if sum(r['family']==family for r in rows) < .95*sum(r['family']==family for r in old['rows']):
                raise ValueError('Source coverage regression: '+family)
    bundle = dict(version=1, checked=datetime.now(timezone.utc).isoformat(), rows=rows, errors=errors,
                  coverage='ESPN full-time only; Russian Cup explicitly dated reports; no claim of exhaustive history')
    raw = encoded(bundle); digest = hashlib.sha256(raw).hexdigest()
    immutable(root / 'snapshots' / (digest + '.json'), raw)
    # Atomic pointer; historical snapshots are never replaced.
    root.mkdir(parents=True, exist_ok=True)
    temp = root / 'latest.new'; temp.write_text(digest, encoding='ascii'); temp.replace(root / 'latest')
    print(json.dumps(dict(snapshot=digest, counts={f: sum(r['family'] == f for r in rows) for f in ('UEL','CUP','NATIONAL')}, errors=len(errors))))
    return bundle, digest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args()
    collect(args.root)
