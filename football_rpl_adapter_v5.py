#!/usr/bin/env python3
"""Season-wide RPL two-source reconciliation.

Read-only research adapter.
No journal writes or production integration.
"""

from datetime import datetime, timezone
from collections import Counter
from zoneinfo import ZoneInfo
import hashlib
import json

import football_rpl_source_v1 as primary
import football_rpl_se_calendar_v1 as secondary
import football_rpl_update_v3 as updater


MSK = ZoneInfo("Europe/Moscow")

SEASON = "2026/2027"
SEASON_START = 2026
TEAMS = set(primary.ALIASES.values())

FINISHED = {"Завершен", "Завершён"}
LIVE = {"Идет", "Идёт", "Перерыв"}
SCHEDULED = {"Не начался"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def parse_secondary_date(text):

    day, month, clock = text.split()

    month_number = primary.MONTHS[month]

    year = (
        SEASON_START
        if month_number >= 7
        else SEASON_START + 1
    )

    hour, minute = map(int, clock.split(":"))

    return datetime(
        year,
        month_number,
        int(day),
        hour,
        minute,
        tzinfo=MSK,
    )


def reconcile(primary_rows, secondary_rounds,
              reference, now):

    require(
        now.tzinfo is not None,
        "Timezone required",
    )

    primary_index = {}
    secondary_index = {}

    counts = Counter()
    round_teams = set()

    for row in primary_rows:

        gw = int(row["gw"])
        home = row["home"]
        away = row["away"]

        require(1 <= gw <= 30, "Invalid round")
        require(home in TEAMS, "Unknown home team")
        require(away in TEAMS, "Unknown away team")
        require(home != away, "Same team twice")

        for team in (home, away):
            require(
                (gw, team) not in round_teams,
                f"Repeated team in round {gw}: {team}",
            )
            round_teams.add((gw, team))

        kickoff = row["kickoff_msk"]

        if kickoff.tzinfo is None:
            kickoff = kickoff.replace(tzinfo=MSK)
        else:
            kickoff = kickoff.astimezone(MSK)

        require(
            kickoff.year == (
                SEASON_START if kickoff.month >= 7
                else SEASON_START + 1
            ),
            "Wrong season date",
        )

        key = (gw, home, away)

        require(
            key not in primary_index,
            f"Duplicate primary fixture: {key}",
        )

        gh, ga = row["gh"], row["ga"]

        require(
            (gh is None and ga is None)
            or (
                type(gh) is int
                and type(ga) is int
                and 0 <= gh <= 30
                and 0 <= ga <= 30
            ),
            f"Invalid primary score: {key}",
        )

        primary_index[key] = dict(
            kickoff=kickoff,
            score=None if gh is None else (gh, ga),
        )

        counts[gw] += 1

    require(bool(counts), "Empty primary calendar")

    for gw in range(1, max(counts) + 1):
        require(
            counts[gw] == 8,
            f"Incomplete published round {gw}: {counts[gw]}",
        )

    for gw, rows in secondary_rounds.items():

        require(len(rows) == 8,
                f"Incomplete secondary round {gw}")

        for row in rows:

            key = (gw, row["home"], row["away"])

            require(
                key not in secondary_index,
                f"Duplicate secondary fixture: {key}",
            )

            status = row["status"]

            require(
                status in FINISHED | LIVE | SCHEDULED,
                f"Unsupported status: {status}",
            )

            score = row["score"]

            if score is not None:

                score = tuple(map(int, score.split(":")))

                require(
                    len(score) == 2
                    and all(0 <= x <= 30 for x in score),
                    f"Invalid secondary score: {key}",
                )

            secondary_index[key] = dict(
                kickoff=parse_secondary_date(row["date"]),
                status=status,
                score=score,
                url=row["url"],
            )

    require(
        set(primary_index) == set(secondary_index),
        "Primary/secondary calendar mismatch",
    )

    results = []
    upcoming = []
    pending = []

    for key in sorted(primary_index):

        gw, home, away = key

        a = primary_index[key]
        b = secondary_index[key]

        require(
            a["kickoff"] == b["kickoff"],
            f"Kickoff conflict: {key}",
        )

        kickoff = a["kickoff"]

        common = dict(
            gw=gw,
            date=kickoff.date().isoformat(),
            home=home,
            away=away,
            kickoff_utc=kickoff.astimezone(
                timezone.utc
            ).isoformat(),
        )

        if b["status"] in FINISHED:

            require(
                kickoff < now,
                f"Future finished result: {key}",
            )

            # One source can publish the final before the other. Today's
            # absent primary result is pending, never a verified final.
            if a["score"] is None and kickoff.date() == now.astimezone(MSK).date():
                pending.append(dict(common, status="awaiting_primary_result"))
                continue

            require(
                a["score"] is not None
                and a["score"] == b["score"],
                f"Result conflict: {key}",
            )

            require(
                bool(b["url"]),
                f"Missing matchcenter URL: {key}",
            )

            results.append(dict(
                common,
                ft_home=a["score"][0],
                ft_away=a["score"][1],
                source="rplstat+sport-express",
                matchcenter_url=b["url"],
                verification="calendar_corroborated",
            ))

        elif b["status"] in SCHEDULED and kickoff > now:

            require(
                a["score"] is None
                and b["score"] is None,
                f"Unexpected future score: {key}",
            )

            upcoming.append(common)

        else:

            pending.append(dict(
                common,
                status=b["status"],
            ))

    result_index = {
        (r["date"], r["home"], r["away"]): r
        for r in results
    }

    require(
        len(result_index) == len(results),
        "Duplicate result identity",
    )

    reference_keys = set()

    for row in reference:

        key = (
            row["date"],
            row["home"],
            row["away"],
        )

        require(
            key not in reference_keys,
            f"Duplicate reference: {key}",
        )

        reference_keys.add(key)

        require(
            key in result_index,
            f"Missing reference result: {key}",
        )

        current = result_index[key]

        require(
            int(row["gw"]) == current["gw"],
            f"Reference round conflict: {key}",
        )

        require(
            int(row["ft_home"]) == current["ft_home"]
            and int(row["ft_away"]) == current["ft_away"],
            f"Reference score conflict: {key}",
        )

    payload = dict(
        schema="bubus_rpl_adapter_v5",
        season=SEASON,
        results=results,
        upcoming=upcoming,
        pending=pending,
        reference_count=len(reference_keys),
        verification="calendar_corroborated",
        production_eligible=False,
    )

    payload["snapshot_id"] = hashlib.sha256(
        json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()

    return payload


def load():

    now = datetime.now(timezone.utc)

    rows = primary.parse_matches(primary.fetch())

    rounds = sorted({
        int(row["gw"]) for row in rows
    })

    raw = secondary.fetch()

    parser = secondary.Parser()
    parser.feed(raw.decode("utf-8", errors="replace"))

    secondary_rounds = {}

    for gw in rounds:

        tokens = secondary.extract_round(
            parser.tokens, gw
        )

        secondary_rounds[gw] = (
            secondary.parse_matches(tokens)
        )

    reference = updater.read_csv(updater.REFERENCE)

    return reconcile(
        rows, secondary_rounds, reference, now
    )


if __name__ == "__main__":

    result = load()

    print("\n=== RPL ADAPTER V5 ===")

    print("Snapshot:", result["snapshot_id"])
    print("Season:", result["season"])
    print("Confirmed reference:", result["reference_count"])
    print("Corroborated results:", len(result["results"]))
    print("Upcoming:", len(result["upcoming"]))
    print("Pending:", len(result["pending"]))

    print("\n=== UPCOMING ===")

    for row in result["upcoming"]:
        print(row)

    print("\n=== SAFETY ===")
    print("PRODUCTION ELIGIBLE: FALSE")
    print("NO FILES MODIFIED")
    print("NO FORECASTS RECORDED")
    print("NO TELEGRAM MESSAGES")
