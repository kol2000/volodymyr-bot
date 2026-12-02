"""Chronological research models for Europa League, Russian Cup and nations.

Candidate selection uses validation only. The last date block is untouched
holdout; its metrics do not select or tune a model. No LLM-generated scores.
"""
from collections import defaultdict
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import re

from football_expansion_data import ROOT, encoded, immutable
from football_score_distribution_v9 import outcome, outcome_probabilities, reweight, summarize

FAMILIES = {'UEL': 'UEL-Math-v1', 'CUP': 'RussianCup-Math-v1', 'NATIONAL': 'National-Math-v1'}
CANDIDATES = ('prior', 'poisson', 'dixon_coles', 'elo20', 'elo40', 'ensemble')


def algorithm_hash():
    return hashlib.sha256(Path(__file__).read_bytes() + encoded(aliases())).hexdigest()


def family(competition):
    value = competition.casefold()
    if re.search(r'жен|молод|юнош|u[- ]?\d|до \d|клубный', value):
        return None
    if value.startswith('лига европы'):
        return 'UEL'
    if value.startswith('кубок россии'):
        return 'CUP'
    if any(x in value for x in ('лига наций', 'сборные', 'чемпионат мира', 'чемпионат европы',
                                 'кубок америки', 'кубок африки', 'кубок азии', 'золотой кубок', 'отбор чм', 'отбор евро')):
        return 'NATIONAL'
    return None


@lru_cache(maxsize=1)
def aliases():
    from goal_videos import ALIASES, norm
    from football_club_names import variants
    from national_team_names import NATIONAL_NAMES
    from soccer365_football import identity
    owners = defaultdict(set)
    clubs = json.loads(Path(__file__).with_name('football_club_names_az.json').read_text(encoding='utf8'))['clubs']
    for row in clubs:
        for name in variants(row):
            owners[norm(identity(name))].add('club:' + str(row['id']))
    # Explicit, established football aliases; ambiguous names are never guessed.
    for ru, names in ALIASES.items():
        ids = owners.get(norm(identity(ru)), set())
        if len(ids) == 1:
            for name in (ru, *names): owners[norm(identity(name))].update(ids)
    national = defaultdict(set)
    for ru, names in NATIONAL_NAMES.items():
        for name in (ru, *names): national[norm(name)].add('nation:' + ru)
    result = ({k: next(iter(v)) for k, v in owners.items() if len(v) == 1},
              {k: next(iter(v)) for k, v in national.items() if len(v) == 1})
    from football_expansion_aliases import CLUBS, NATIONS
    for index, text in enumerate((CLUBS, NATIONS)):
        explicit = {}
        for line in text.strip().splitlines():
            names = line.split('|'); primary = ('nation:' if index else 'club:explicit:') + names[0].casefold()
            # Retain the existing country ID for all its other aliases.
            if index: primary = result[index].get(norm(names[0]), primary)
            for name in names:
                key = norm(name if index else identity(name))
                if key in explicit and explicit[key] != primary: raise ValueError('Alias collision')
                explicit[key] = primary
        # Existing synonyms of a renamed ID must move with it.
        replacements = {result[index][k]:v for k,v in explicit.items() if k in result[index]}
        result[index].update({k:replacements.get(v,v) for k,v in result[index].items()})
        result[index].update(explicit)
    return result


def team(name, kind):
    from goal_videos import norm
    from soccer365_football import identity
    key = norm(name if kind == 'NATIONAL' else identity(name))
    index = aliases()[kind == 'NATIONAL']
    return index.get(key, 'unmapped:' + key)


def grid(home, away, rho=0):
    h = [math.exp(-home) * home ** i / math.factorial(i) for i in range(13)]
    a = [math.exp(-away) * away ** i / math.factorial(i) for i in range(13)]
    g = {(i, j): h[i] * a[j] for i in range(13) for j in range(13)}
    for score, factor in {(0,0): 1-home*away*rho, (0,1): 1+home*rho,
                          (1,0): 1+away*rho, (1,1): 1-rho}.items():
        g[score] *= max(.01, factor)
    total = sum(g.values())
    return {s: p/total for s, p in g.items()}


class State:
    def __init__(self):
        self.form = defaultdict(list)
        self.rating = {k: defaultdict(lambda: 1500.) for k in (20, 40)}
        self.counts = [1., 1., 1.]
        self.home_goals = self.away_goals = 0
        self.n = 0

    def predict(self, home, away, neutral=False):
        avg_h = (self.home_goals + 15) / (self.n + 10)
        avg_a = (self.away_goals + 12) / (self.n + 10)
        avg = (avg_h + avg_a) / 2
        def form(t):
            rows = self.form[t][-20:]
            return ((sum(x[0] for x in rows) + 8*avg)/(len(rows)+8),
                    (sum(x[1] for x in rows) + 8*avg)/(len(rows)+8))
        hf, ha = form(home); af, aa = form(away)
        lh = min(5., max(.15, hf*aa/avg * (1 if neutral else avg_h/avg)))
        la = min(5., max(.15, af*ha/avg * (1 if neutral else avg_a/avg)))
        base = grid(lh, la)
        values = {'poisson': base, 'dixon_coles': grid(lh, la, -.08)}
        total = sum(self.counts)
        values['prior'] = reweight(grid(avg if neutral else avg_h, avg if neutral else avg_a), tuple(c/total for c in self.counts))
        for k in (20, 40):
            diff = self.rating[k][home] - self.rating[k][away] + (0 if neutral else 65)
            expected = 1/(1+10**(-diff/400))
            draw = max(.12, min(.32, .28*math.exp(-abs(diff)/650)))
            values['elo'+str(k)] = reweight(base, ((1-draw)*expected, draw, (1-draw)*(1-expected)))
        values['ensemble'] = {s: (base[s]+values['elo20'][s])/2 for s in base}
        return values

    def update_day(self, rows):
        # All ratings for this date are computed before any update on that date.
        changes = {k: defaultdict(float) for k in (20, 40)}
        for row in rows:
            h, a = row['h'], row['a']; gh, ga = row['score']
            actual = 1 if gh > ga else .5 if gh == ga else 0
            for k in (20, 40):
                diff = self.rating[k][h] - self.rating[k][a] + (0 if row['neutral'] else 65)
                delta = k*(actual - 1/(1+10**(-diff/400)))
                changes[k][h] += delta; changes[k][a] -= delta
            self.form[h].append((gh, ga)); self.form[a].append((ga, gh))
            self.home_goals += gh; self.away_goals += ga; self.n += 1
            self.counts[outcome((gh, ga))] += 1
        for k in changes:
            for t, delta in changes[k].items(): self.rating[k][t] += delta


def prepared(rows, kind, before):
    unique = {}
    for r in rows:
        if r['family'] != kind or r['date'] >= before: continue
        value = dict(r, h=team(r['home'], kind), a=team(r['away'], kind))
        key = (r['date'], value['h'], value['a'])
        if key in unique and unique[key]['score'] != value['score']:
            raise ValueError('Historical fixture conflict')
        if value['h'] == value['a']: raise ValueError('Ambiguous team identity')
        unique[key] = value
    return sorted(unique.values(), key=lambda r: (r['date'], r['h'], r['a']))


def scores(samples):
    if not samples: raise ValueError('Empty evaluation block')
    n = len(samples)
    calibration = defaultdict(list)
    for p,y in samples:
        pick=max(range(3),key=lambda i:p[i]);confidence=p[pick]
        calibration[min(9,int(confidence*10))].append((confidence,int(pick==y)))
    ece=sum(abs(sum(c for c,_ in block)-sum(hit for _,hit in block)) for block in calibration.values())/n
    return dict(n=n, logloss=sum(-math.log(max(1e-12,p[y])) for p,y in samples)/n,
                brier=sum(sum((p[i]-(i==y))**2 for i in range(3)) for p,y in samples)/n,
                calibration_ece_10_bins=ece,
                accuracy=sum(max(range(3),key=lambda i:p[i])==y for p,y in samples)/n)


def experiment(rows):
    days = sorted({r['date'] for r in rows})
    if len(days) < 30 or len(rows) < 100: raise ValueError('Too little historical coverage')
    val_start, hold_start = days[int(len(days)*.6)], days[int(len(days)*.8)]
    bins = {part: {name: [] for name in CANDIDATES} for part in ('validation','holdout')}
    by_day = defaultdict(list)
    for r in rows: by_day[r['date']].append(r)
    state = State()
    for day in days:
        for r in by_day[day]:
            if day < val_start: continue
            part = 'holdout' if day >= hold_start else 'validation'
            for name, g in state.predict(r['h'],r['a'],r['neutral']).items():
                bins[part][name].append((outcome_probabilities(g),outcome(tuple(r['score']))))
        state.update_day(by_day[day])
    metrics = {part: {name:scores(s) for name,s in values.items()} for part,values in bins.items()}
    chosen = min(CANDIDATES, key=lambda n: metrics['validation'][n]['logloss'])
    return dict(selected=chosen, validation_start=val_start, holdout_start=hold_start,
                last_date=days[-1], rows=len(rows), metrics=metrics,
                selection='minimum validation logloss; frozen before holdout; no holdout tuning')


def read_snapshot(root=ROOT):
    digest = (root/'latest').read_text(encoding='ascii').strip()
    if not re.fullmatch('[a-f0-9]{64}', digest): raise ValueError('Invalid snapshot pointer')
    raw = (root/'snapshots'/(digest+'.json')).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest: raise ValueError('Snapshot checksum mismatch')
    return json.loads(raw), digest


def research(root=ROOT):
    bundle, digest = read_snapshot(root)
    cutoff = datetime.now(timezone.utc).date().isoformat()
    report = dict(version=1, algorithm_sha256=algorithm_hash(), snapshot=digest, before=cutoff, families={})
    for kind in FAMILIES:
        report['families'][kind] = experiment(prepared(bundle['rows'],kind,cutoff))
        print(kind, json.dumps(report['families'][kind],ensure_ascii=False), flush=True)
    raw = encoded(report); key = hashlib.sha256(raw).hexdigest()
    immutable(root/'research'/(key+'.json'),raw)
    pointer = root/'selection.new'; pointer.write_text(key,encoding='ascii'); pointer.replace(root/'selection')
    return report


def calculate_match(match, now=None, root=ROOT):
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or match.kickoff <= now.timestamp() or match.status != 'scheduled':
        raise ValueError('Not a confirmed future fixture')
    kind = family(match.competition)
    if kind not in FAMILIES: raise ValueError('Unsupported expansion competition')
    bundle, digest = read_snapshot(root)
    checked = datetime.fromisoformat(bundle['checked'])
    if not 0 <= (now-checked).total_seconds() <= 7*86400:
        raise ValueError('History refresh overdue')
    key = (root/'selection').read_text(encoding='ascii').strip()
    if not re.fullmatch('[a-f0-9]{64}',key): raise ValueError('Invalid selection pointer')
    raw = (root/'research'/(key+'.json')).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=key: raise ValueError('Research checksum mismatch')
    research_report = json.loads(raw)
    if research_report.get('algorithm_sha256') != algorithm_hash():
        raise ValueError('Model code differs from evaluated selection')
    selection = research_report['families'][kind]
    if research_report['before'] > now.date().isoformat(): raise ValueError('Future model selection')
    rows = prepared(bundle['rows'],kind,now.date().isoformat())
    state = State(); by_day = defaultdict(list)
    for row in rows: by_day[row['date']].append(row)
    for day in sorted(by_day): state.update_day(by_day[day])
    home, away = team(match.home,kind), team(match.away,kind)
    # Calendar does not guarantee venue: neutral prior for nationals/cup final.
    neutral = kind == 'NATIONAL' or 'финал' in str(getattr(match,'round','')).casefold()
    selected = selection['selected']
    g = state.predict(home,away,neutral)[selected]
    summary = summarize(g); p = summary['probabilities']; pick = max(range(3),key=lambda i:p[i])
    score = max((s for s in g if outcome(s)==pick),key=g.get)
    return dict(model=FAMILIES[kind], league=kind, competition=match.competition,
        home=match.home, away=match.away, kickoff=match.kickoff, match_id=str(match.id),
        production_eligible=False, engine_version='expansion-math-v1:'+selected,
        probabilities=dict(zip(('home','draw','away'),p)), score=list(score),
        score_probability=g[score], expected_goals=dict(home=summary['expected_home'],away=summary['expected_away']),
        over={str(k):v for k,v in summary['over'].items()}, btts=summary['btts'],
        snapshot_id=digest, selection_id=key, history_count=len(rows), training_before=now.date().isoformat(),
        team_history=[len(state.form[home]),len(state.form[away])], used=selected,
        venue_assumption='neutral' if neutral else 'listed_home')


def check_ready(root=ROOT):
    from types import SimpleNamespace
    now=datetime.now(timezone.utc)
    for competition in ('Лига Европы УЕФА','Кубок России','Лига наций УЕФА'):
        candidate=SimpleNamespace(competition=competition,home='Рома',away='Порту',
            id='preflight:no-publication',kickoff=now.timestamp()+86400,status='scheduled')
        value=calculate_match(candidate,now,root)
        print(value['model'],value['used'],value['history_count'])


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    check_ready() if args.check else research()
