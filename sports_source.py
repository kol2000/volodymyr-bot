"""Sports.ru football data adapter."""

from datetime import datetime
import time
import re

from live_football import Match, Goal, FootballError
from sports_ssr import extract_match_state


STATUS_MAP = {
    "NOT_STARTED": "scheduled",
    "CLOSED": "finished",
    "LIVE": "live",
}

SOURCE = "Sports.ru"


def parse_time(value):
    if not isinstance(value, str):
        raise FootballError("sports_invalid_time")

    dt = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if dt.tzinfo is None:
        raise FootballError("sports_missing_timezone")

    return dt.timestamp()


def valid_score(home, away):
    return all(
        type(n) is int and 0 <= n <= 50
        for n in (home, away)
    )


def parse_match(html, expected=None, now=None, *, confirm_timeline=None):
    state = extract_match_state(html)

    raw = state["football-online-match"]
    teams = state["football-online-teams"]
    events = state["football-online-events"]["events"]

    home = teams["home"]["name"]
    away = teams["away"]["name"]

    kickoff = parse_time(raw["scheduledAt"])

    match_id = str(raw["id"])

    if not match_id.isdigit():
        raise FootballError("sports_invalid_id")

    path = raw["linkToHub"]

    if not re.fullmatch(
        r"/football/match/[a-zA-Z0-9_-]+/",
        path
    ):
        raise FootballError("sports_invalid_url")

    status = STATUS_MAP.get(
        raw["matchStatus"], "unknown"
    )

    # Only verified live periods are accepted.
    if status == "live":
        period = raw.get("periodId")

        if period == "HALF_TIME":
            status = "break"

        elif period not in (
            "FIRST_HALF",
            "SECOND_HALF",
        ):
            status = "unknown"

    score = raw["scores"]

    hs = score.get("home")
    aws = score.get("away")

    if status == "scheduled":
        hs, aws = None, None
    elif not valid_score(hs, aws):
        raise FootballError("sports_invalid_score")

    goals = []
    used = set()

    previous = (0, 0)
    complete = True
    repair = False

    for event in reversed(events):

        if event.get("type") != "SCORE_CHANGE":
            continue

        event_id = str(event.get("id") or "")

        if not event_id or event_id in used:
            complete = False
            break

        used.add(event_id)

        after = (
            event.get("homeScore"),
            event.get("awayScore")
        )

        if not valid_score(*after):
            complete = False
            break

        delta = (
            after[0] - previous[0],
            after[1] - previous[1]
        )

        # Some final pages repeat the final score on an earlier goal. Only
        # allow a reconstruction if an independent feed confirms every step.
        if (confirm_timeline and status=='finished' and raw.get('periodId')=='FULL_TIME'
                and event.get('team') in ('home','away') and after==(hs,aws)
                and delta not in ((1,0),(0,1))):
            repair=True
            delta=(1,0) if event['team']=='home' else (0,1)
            after=tuple(a+b for a,b in zip(previous,delta))

        if delta not in ((1, 0), (0, 1)):
            complete = False
            break

        expected_team = "home" if delta == (1, 0) else "away"

        if event.get("team") != expected_team:
            complete = False
            break

        player = (
            event.get("goalScorer") or {}
        ).get("name")

        minute = event.get("matchTime")
        added = event.get("stoppageMin")

        if (
            not player
            or type(minute) is not int
            or not 1 <= minute <= 130
        ):
            complete = False
            break

        if added is not None and (
            type(added) is not int
            or not 0 <= added <= 30
        ):
            complete = False
            break

        minute_text = str(minute)

        if added:
            minute_text += "+" + str(added)

        minute_text += "′"

        kind = event.get("typeScore")

        # Only verified scoring event types are accepted.
        if kind not in ("NONE", "OWN_GOAL", "PENALTY"):
            complete = False
            break

        goals.append(Goal(
            id="sports:" + event_id,
            score=after,
            minute=minute_text,
            player=player,
            kind={"OWN_GOAL": "own-goal", "PENALTY": "penalty-goal"}.get(kind, "goal"),
            description=""
        ))

        previous = after

    if status in ("live", "break", "finished"):
        if previous != (hs, aws):
            complete = False

    if status in ("live", "break", "finished") and not complete:
        raise FootballError("sports_inconsistent_score_timeline")

    if status not in ("live", "break", "finished"):
        goals = []

    labels = {
        "scheduled": "Не начался",
        "finished": "Завершён",
        "live": "Идёт матч",
        "break": "Перерыв",
        "unknown": "Статус не подтверждён"
    }

    match = Match(
        id="sports:" + match_id,
        competition=raw["tournamentName"],
        home=home,
        away=away,
        kickoff=kickoff,
        status=status,
        label=labels[status],
        home_score=hs,
        away_score=aws,
        url="https://www.sports.ru" + path,
        goals=tuple(goals),
        source=SOURCE,
        checked=time.time() if now is None else now
    )

    if repair and not confirm_timeline(match):
        raise FootballError("sports_inconsistent_score_timeline")
    if expected is not None:
        if (
            match.home != expected.home
            or match.away != expected.away
            or match.competition != expected.competition
            or abs(match.kickoff - expected.kickoff) > 300
        ):
            raise FootballError(
                "sports_match_identity_mismatch"
            )

    return match
