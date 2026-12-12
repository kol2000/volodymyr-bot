"""Reconcile scheduled forecasts with dated fixtures and verified league finals."""
from datetime import datetime
from types import SimpleNamespace

from live_football import FootballError, Match, MOSCOW
from sports_calendar import DatedCalendar
from sports_identity import same_match, competition_key, preserve_identity
from sports_shadow import fetch_match
from sports_source import parse_match
from soccer365_football import live_identity

calendar = DatedCalendar()

V8_NAMES = dict(epl='Чемпионат Англии',seriea='Чемпионат Италии',
                laliga='Чемпионат Испании',bundesliga='Чемпионат Германии',
                ligue1='Чемпионат Франции')


def verified_upcoming(candidate, day, now):
    """Require the dated listing and a fresh individual match page to agree."""
    from dataclasses import replace
    name=V8_NAMES.get(competition_key(candidate.competition))
    if (not name or datetime.fromtimestamp(candidate.kickoff,MOSCOW).date()!=day
            or candidate.kickoff<=now+300):
        raise FootballError('reserve_not_upcoming')
    match=parse_match(fetch_match(candidate.url))
    if (not same_match(candidate,match) or candidate.kickoff!=match.kickoff
            or candidate.url!=match.url or match.status!='scheduled'
            or not match.id.startswith('sports:')):
        raise FootballError('reserve_schedule_mismatch')
    return replace(match,competition=name)


def retained_agreement(record, match, path=None):
    import sqlite3, json
    from contextlib import closing
    from common import STATE
    from live_football import PREFIX
    path = path or STATE / 'bot.sqlite3'
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=3)) as db:
        row = db.execute('SELECT value FROM settings WHERE key=?', (PREFIX+'fnk_selection',)).fetchone()
    candidates = [m for m in json.loads(row[0]) if m['id'] == record['match_id']] if row else []
    return candidates[0] if len(candidates) == 1 else None


def reserve_final(record):
    original = SimpleNamespace(**record, id=record['match_id'])
    if record['kind'] != 'european_league' or competition_key(original.competition) not in (
            'epl', 'laliga', 'seriea', 'bundesliga', 'ligue1'):
        raise FootballError('reserve_unsupported')
    day = datetime.fromtimestamp(original.kickoff, MOSCOW).date()
    options = [m for m in calendar(day) if same_match(m, original)]
    if len(options) != 1 or options[0].kickoff != original.kickoff:
        raise FootballError('reserve_ambiguous_or_rescheduled')
    candidate = options[0]
    try:
        final = parse_match(fetch_match(candidate.url))
    except (KeyError, TypeError, IndexError) as error:
        raise FootballError('reserve_invalid_page') from error
    if (final.status != 'finished' or not same_match(final, original)
            or (original.id.startswith('sports:') and final.id!=original.id)
            or final.kickoff != original.kickoff or final.url != candidate.url):
        raise FootballError('reserve_final_unverified')
    return preserve_identity(final, original)


def complete_schedule(matches, day, records, now):
    result = list(matches)
    def pair(m):
        return live_identity(m.home), live_identity(m.away)
    for r in records:
        if datetime.fromtimestamp(r['kickoff'], MOSCOW).date() != day:
            continue
        item = SimpleNamespace(**r)
        if any(m.id == r['match_id'] or pair(m) == pair(item) for m in result):
            continue
        # A saved fixture alone cannot prove current status or a final score.
        try:
            options = [m for m in calendar(day) if pair(m) == pair(item)
                       and competition_key(m.competition)
                       and competition_key(m.competition) == competition_key(item.competition)]
        except (FootballError, OSError, ValueError):
            options = []
        if options and (len(options) != 1 or options[0].kickoff != item.kickoff):
            continue
        verified = bool(options)
        scheduled = verified and item.kickoff > now
        from forecast_notifications import confirmed
        from forecast_service import JOURNAL
        final = confirmed(JOURNAL, r) if item.kickoff <= now else None
        if final:
            result.append(Match(id=r['match_id'], home=item.home, away=item.away,
                competition=item.competition, kickoff=item.kickoff, status='finished',
                label='Основное время', home_score=final['score_90'][0],
                away_score=final['score_90'][1], url=final['source'], source='Журнал результатов'))
            continue
        result.append(Match(id=r['match_id'], home=item.home, away=item.away,
            competition=item.competition, kickoff=item.kickoff,
            status='scheduled' if scheduled else 'unknown',
            label='Статус не подтверждён' if verified else 'По журналу прогнозов · расписание не подтверждено',
            home_score=None, away_score=None, url=r['source_url'],
            source='Sports.ru' if verified else 'Журнал прогнозов'))
    return sorted(result, key=lambda m: (m.kickoff, m.id))
