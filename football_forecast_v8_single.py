#!/usr/bin/env python3
"""Bubus Forecast V8: single-match research interface.

Accepts an already selected Soccer365 Match object.

No Telegram publication.
No database writes.
No production authorization.
"""

import math
import re

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import soccer365_football as soccer
import football_soccer365_v8_mapping_v1 as mapping_module
import football_forecast_data_live_v1 as loader
import football_forecast_research_v8_1 as research
import football_forecast_readiness_v1 as readiness
import football_forecast_live_v7 as engine
import football_totals_research_v1 as totals

from football_forecast_formatter_v1 import render_forecast


MOSCOW = ZoneInfo("Europe/Moscow")


class V8Unavailable(Exception):
    """V8 cannot safely handle this match."""


RESULT_GRACE_SECONDS = 6 * 3600


def recent_pending_result(row, now, max_age=RESULT_GRACE_SECONDS):
    """Temporarily tolerate a recently started unresolved fixture."""

    if row.get("state_status") != "STATE_UNAVAILABLE":
        return False

    if row.get("schedule_status") != "TIMED":
        return False

    for field in (
        "finished",
        "home_score",
        "away_score",
        "result_source",
        "result_date",
    ):
        if field not in row or row[field] is not None:
            return False

    try:
        kickoff = datetime.fromisoformat(
            row["kickoff_candidate_utc"]
        )

        if kickoff.tzinfo is None:
            return False

        day = date.fromisoformat(row["date"])

        if kickoff.astimezone(MOSCOW).date() != day:
            return False

    except (KeyError, ValueError, TypeError):
        return False

    elapsed = (now - kickoff).total_seconds()

    return 0 <= elapsed < max_age


def recent_unverified_day(row, now, *, settled_kickoff=None):
    """Exclude a whole dated day; never trust an unverified kickoff hour."""
    if (row.get('schedule_status') not in ('TIMED_UNVERIFIED', 'DISCOVERED')
            or row.get('kickoff_verified') is not False
            or row.get('state_status') != 'STATE_UNAVAILABLE'):
        return False
    if any(field not in row or row[field] is not None for field in
           ('finished','home_score','away_score','result_source','result_date')):
        return False
    try:
        day = date.fromisoformat(row['date'])
        if row['schedule_status'] == 'DISCOVERED':
            # Date-only calendars do not supply a kickoff. Exclude the whole
            # incomplete day rather than inventing an hour or a final score.
            if 'kickoff_candidate_utc' not in row or row['kickoff_candidate_utc'] is not None:
                return False
        else:
            candidate = datetime.fromisoformat(row['kickoff_candidate_utc'])
            if candidate.tzinfo is None or candidate.astimezone(MOSCOW).date() != day:
                return False
        start = datetime(day.year, day.month, day.day, tzinfo=MOSCOW)
        if settled_kickoff is not None:
            start = datetime.fromtimestamp(settled_kickoff, MOSCOW)
            if start.date() != day:
                return False
    except (ValueError,TypeError,KeyError):
        return False
    return day < now.astimezone(MOSCOW).date() and 0 <= (now-start).total_seconds() < 48*3600


def settled_recent_fixture(row, now):
    """Anchor a date-only delay to one locally settled kickoff. Never import its score."""
    import json
    from forecast_service import JOURNAL, identity, checksum
    from forecast_report_selection import select
    from forecast_weekly import outcome
    if row.get('schedule_status') != 'DISCOVERED' or not row.get('home') or not row.get('away'):
        return False
    try:
        day = date.fromisoformat(row['date'])
        if (now.astimezone(MOSCOW).date()-day).days != 2:
            return False
        league = row['competition']
        teams = mapping_module.load_mapping((league,))[league]
        records = [r for r in select(JOURNAL)
                   if mapping_module.LEAGUES.get(r['competition']) == league
                   and datetime.fromtimestamp(r['kickoff'], MOSCOW).date() == day
                   and mapped_team(teams, r['home']) == row['home']
                   and mapped_team(teams, r['away']) == row['away']]
        if len(records) != 1:
            return False
        record = records[0]
        result = json.loads((JOURNAL/'results'/(identity(record)+'.json')).read_text())
        score = result['score_90']
        kickoff = record['kickoff']
        return (result['forecast_sha256'] == checksum(record)
                and result['match_id'] == record['match_id']
                and result['competition'] == record['competition']
                and result.get('verified_kickoff', kickoff) == kickoff
                and isinstance(score, list) and len(score) == 2
                and all(type(v) is int and 0 <= v <= 30 for v in score)
                and result['actual'] == outcome(score)
                and kickoff <= result['checked'] <= now.timestamp()
                and recent_unverified_day(row, now, settled_kickoff=kickoff))
    except (OSError, KeyError, TypeError, ValueError, RuntimeError):
        return False


def training_cutoff(info, now):
    """Use a complete earlier day for a bounded provider delay, never fill scores."""
    as_of = now.astimezone(MOSCOW).date()
    if single_match_ready(info, now):
        return as_of
    if (info['status'] != 'BLOCKED' or info['quarantined'] or info['undated']
            or not info['unresolved']):
        raise V8Unavailable('League history has unresolved integrity issues')
    if not all(recent_pending_result(row, now, max_age=48*3600) or recent_unverified_day(row, now)
               or settled_recent_fixture(row, now)
               for row in info['unresolved']):
        raise V8Unavailable('League results missing beyond bounded delay or invalid')
    cutoff = min(date.fromisoformat(row['date']) for row in info['unresolved'])
    if not cutoff < as_of:
        raise V8Unavailable('Invalid complete-day cutoff')
    return cutoff


def single_match_ready(info, now=None):
    """Allow narrowly defined temporary calendar gaps."""

    now = now or datetime.now(timezone.utc)

    if now.tzinfo is None:
        raise ValueError("Timezone required")

    if info["quarantined"]:
        return False

    if info["status"] == "READY_CANDIDATE":
        return not info["undated"] and not info["unresolved"]

    if info["status"] != "BLOCKED":
        return False

    if not info["undated"] and not info["unresolved"]:
        return False

    if any(
        not recent_pending_result(row, now)
        for row in info["unresolved"]
    ):
        return False

    return all(
        row.get("competition") == "LaLiga"
        and row.get("schedule_status") == "DATE_UNCONFIRMED"
        and row.get("state_status") == "STATE_UNAVAILABLE"
        and row.get("date") is None
        and row.get("kickoff_candidate_utc") is None
        and row.get("finished") is None
        and row.get("home_score") is None
        and row.get("away_score") is None
        and row.get("result_source") is None
        and row.get("result_date") is None
        for row in info["undated"]
    )


def confirmed_shift(match, rows, league, home, away, day):
    """Only undetermined dates of unique, unplayed fixtures with two current sources."""
    from espn_finals import confirms_schedule
    pair = [r for r in rows if r['competition']==league and r['home']==home and r['away']==away]
    if len(pair)!=1 or not str(match.id).startswith(('sports:', 'fnk:')):
        return []
    row=pair[0]
    if (row.get('schedule_status')!='DISCOVERED' or row.get('state_status')!='STATE_UNAVAILABLE'
            or row.get('kickoff_verified') is not False or row.get('kickoff_candidate_utc') is not None
            or any(row.get(k) is not None for k in ('finished','home_score','away_score','result_source','result_date'))
            or not row.get('date') or not 1<=abs((date.fromisoformat(row['date'])-day).days)<=3):
        return []
    return pair if confirms_schedule(match) else []


def supported_source_match(match, now):
    """Retain provider identity; never invent a Soccer365 ID for an FNK game."""
    if re.fullmatch(r's365:\d+', str(match.id)):
        return True
    if re.fullmatch(r'sports:[1-9]\d*',str(match.id)):
        from sports_identity import competition_key
        from espn_finals import LEAGUES
        checked=getattr(match,'checked',0)
        return bool(getattr(match,'source','')=='Sports.ru'
                    and competition_key(match.competition) in LEAGUES
                    and re.fullmatch(r'https://www\.sports\.ru/football/match/[a-zA-Z0-9_-]+/',match.url)
                    and type(checked) in (float,int) and math.isfinite(checked)
                    and 0<=now.timestamp()-checked<=900)
    found = re.fullmatch(r'fnk:(20\d{2}):([1-9]\d*)', str(match.id))
    if not found:
        return False
    from urllib.parse import urlsplit
    from kulichki_football import PATH
    url = urlsplit(getattr(match, 'url', ''))
    path = PATH.fullmatch(url.path)
    checked = getattr(match, 'checked', 0)
    return bool(url.scheme == 'https' and url.netloc == 'football.kulichki.net'
                and not url.query and not url.fragment and path
                and path.groups() == found.groups()
                and type(checked) in (float, int) and math.isfinite(checked)
                and 0 <= now.timestamp() - checked <= 900)


def mapped_team(teams, name):
    direct = teams.get(soccer.identity(name))
    if direct:
        return direct
    aliases = {team for key, team in teams.items()
               if soccer.live_identity(key) == soccer.live_identity(name)}
    return next(iter(aliases)) if len(aliases) == 1 else None


def calculate_match(match, now=None):
    """Calculate one V8 research forecast.

    Returns a formatted message.

    Raises V8Unavailable when the match is ineligible.

    This interface is for isolated tests only.
    """

    if now is None:
        now = datetime.now(timezone.utc)

    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")

    now = now.astimezone(timezone.utc)

    # ---------------------------------------
    # 1. Validate selected Soccer365 match
    # ---------------------------------------

    match_id = str(match.id)

    if not supported_source_match(match, now):
        raise V8Unavailable(
            "Unsupported match identity"
        )

    if match.status != "scheduled":
        raise V8Unavailable(
            "Match is not scheduled"
        )

    if not isinstance(match.kickoff, (int, float)):
        raise V8Unavailable(
            "Missing kickoff timestamp"
        )

    if (
        not math.isfinite(match.kickoff)
        or match.kickoff <= now.timestamp()
    ):
        raise V8Unavailable(
            "Match has already started"
        )

    day = datetime.fromtimestamp(
        match.kickoff,
        MOSCOW,
    ).date()

    as_of = now.astimezone(MOSCOW).date()

    # ---------------------------------------
    # 2. Identify European competition
    # ---------------------------------------

    league = mapping_module.LEAGUES.get(
        match.competition
    )

    if league is None:
        raise V8Unavailable(
            "Competition is not supported by V8"
        )

    mapping = mapping_module.load_mapping((league,))

    home = mapped_team(mapping[league], match.home)
    away = mapped_team(mapping[league], match.away)

    if not home or not away:
        raise V8Unavailable(
            "Team mapping unavailable"
        )

    # ---------------------------------------
    # 3. Preliminary league readiness
    # ---------------------------------------

    readiness_report = readiness.evaluate(
        as_of=as_of,
        leagues=(league,),
    )

    info = readiness_report["leagues"][league]

    history_before = training_cutoff(info, now)

    # ---------------------------------------
    # 4. Load validated snapshot
    # ---------------------------------------

    season = loader.load_current_matches(leagues=(league,))

    if (
        season["snapshot_id"]
        != readiness_report["snapshot_id"]
    ):
        raise V8Unavailable(
            "Snapshot changed during calculation"
        )

    # ---------------------------------------
    # 5. Build current historical context
    # ---------------------------------------

    context = research.build_context(
        as_of=as_of,
        season_data=(
            season["matches"],
            season["counts"],
        ),
        leagues=(league,),
        include_today=True,
    )

    combined = context["combined"]
    bridge = context["bridge"]

    # ---------------------------------------
    # 6. Find exact match in V8 calendar
    # ---------------------------------------

    matching = [
        row
        for fixture_day, fixture_league, row
        in context["upcoming"]
        if (
            fixture_day == day
            and fixture_league == league
            and row["home"] == home
            and row["away"] == away
        )
    ]

    if not matching and (day-as_of).days <= research.HORIZON_DAYS:
        matching = confirmed_shift(match, season["matches"], league, home, away, day)
    if len(matching) != 1:
        raise V8Unavailable(
            "Match not uniquely identified "
            "in V8 calendar"
        )

    # ---------------------------------------
    # 7. Resolve historical team identities
    # ---------------------------------------

    home_id = bridge[league][home][
        "historical_id"
    ]

    away_id = bridge[league][away][
        "historical_id"
    ]

    # ---------------------------------------
    # 8. Build prematch historical input
    # ---------------------------------------

    past = [
        m for m in combined
        if m.day < history_before
    ]

    if not past:
        raise V8Unavailable(
            "Historical data unavailable"
        )

    ratings = engine.rating_before(
        combined,
        history_before,
    )

    fixture = {
        "league": league,
        "day": day,
        "home_id": home_id,
        "away_id": away_id,
    }

    # ---------------------------------------
    # 9. Calculate predictions
    # ---------------------------------------

    predictions, reason = engine.forecast_at(
        fixture,
        past,
        ratings,
    )

    if predictions is None:
        raise V8Unavailable(
            f"Outcome unavailable: {reason}"
        )

    goals = totals.analyze(
        home_id,
        away_id,
        past,
        league,
        day,
    )

    if goals is None:
        raise V8Unavailable(
            "Totals unavailable"
        )

    probs = tuple(predictions["V3"])

    if (
        len(probs) != 3
        or not all(
            math.isfinite(p) and 0 <= p <= 1
            for p in probs
        )
        or abs(sum(probs) - 1) > 0.001
    ):
        raise V8Unavailable(
            "Invalid probabilities"
        )

    # ---------------------------------------
    # 10. Render existing forecast format
    # ---------------------------------------

    message = render_forecast(
        league=league,
        match_date=day,
        home=match.home,
        away=match.away,
        probabilities=probs,
        goals=goals,
        verified=False,
    )

    score = goals["most_likely_score"]

    if (
        len(score) != 2
        or not all(type(x) is int and 0 <= x <= 12 for x in score)
    ):
        raise V8Unavailable("Invalid predicted score")

    return {
        "schema": "bubus_v8_single_forecast_v1",
        "model": "V8",
        "engine": "V3",
        "league": league,
        "competition": match.competition,
        "match_id": str(match.id),
        "calendar_match_id": str(matching[0]["match_id"]),
        "home": match.home,
        "away": match.away,
        "kickoff": match.kickoff,
        "created_utc": now.isoformat(),
        "snapshot_id": season["snapshot_id"],
        "training_before": history_before.isoformat(),
        "data_delay_days": (as_of - history_before).days,
        "pending_results": len(info['unresolved']) if history_before < as_of else 0,
        "history_count": len(past),
        "probabilities": {
            "home": probs[0],
            "draw": probs[1],
            "away": probs[2],
        },
        "expected_goals": {
            "home": goals["expected_home"],
            "away": goals["expected_away"],
        },
        "over": {
            str(k): v
            for k, v in goals["over"].items()
        },
        "btts": goals["btts"],
        "score": list(score),
        "message": message,
        "verified": False,
        "production_eligible": False,
    }


def forecast_match(match, now=None):
    """Backward-compatible formatted research forecast."""

    return calculate_match(match, now=now)["message"]


