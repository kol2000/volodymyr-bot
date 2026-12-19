#!/usr/bin/env python3
"""Bubus Europe Adapter V1.

Unified read-only calendar adapter for:

- EPL
- LaLiga
- SerieA
- Bundesliga
- Ligue1

Season: 2026/27

STRICTLY READ ONLY / OFFLINE.

This version reads immutable season calendars only.

No state reconstruction.
No forecast calculations.
No database writes.
No Telegram messages.

All kickoff times remain UNVERIFIED.
"""

import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent

BASE = (
    ROOT
    / "state"
    / "football_live"
    / "calendars"
)

EXPECTED = {
    "EPL": 380,
    "LaLiga": 380,
    "SerieA": 380,
    "Bundesliga": 306,
    "Ligue1": 306,
}

DIRECTORIES = {
    "EPL": "epl",
    "LaLiga": "laliga",
    "SerieA": "seriea",
    "Bundesliga": "bundesliga",
    "Ligue1": "ligue1",
}

EXPECTED_SCHEMAS = {
    "EPL": "bubus-epl-season-v1",
    "LaLiga": "bubus-laliga-calendar-v2",
    "SerieA": "bubus-seriea-calendar-v1",
    "Bundesliga": "bubus-bundesliga-calendar-v3",
    "Ligue1": "bubus-ligue1-calendar-v1",
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def read_json(path):

    require(
        path.is_file(),
        "Missing file: " + str(path),
    )

    return json.loads(
        path.read_text(encoding="utf-8")
    )


def _calendar_candidate(league, path):
    import hashlib
    from datetime import timezone
    manifest = read_json(path / "manifest.json")
    raw = (path / "calendar.json").read_bytes()
    calendar = json.loads(raw)
    require(isinstance(manifest, dict) and isinstance(calendar, dict), "invalid root")
    code = {"EPL": "E0", "LaLiga": "SP1", "SerieA": "IT1",
            "Bundesliga": "DE1", "Ligue1": "ligue1"}[league]
    require(manifest.get("schema") == f"bubus-{DIRECTORIES[league]}-season-archive-v1"
            and manifest.get("content_id", manifest.get("calendar_id")) == path.name,
            "invalid manifest or archive ID")
    require(calendar.get("schema") == EXPECTED_SCHEMAS[league]
            and calendar.get("competition") == code and calendar.get("season") == "2026-27"
            and manifest.get("competition", code) == code
            and manifest.get("season", "2026-27") == "2026-27", "wrong season or league")
    if league in ("SerieA", "Bundesliga", "Ligue1"):
        digest = (manifest["files"]["calendar.json"]["sha256"] if league == "Ligue1"
                  else manifest["calendar_sha256"])
        require(hashlib.sha256(raw).hexdigest() == digest, "calendar checksum mismatch")
    rows = calendar["matches"]
    require(isinstance(rows, list) and len(rows) == EXPECTED[league], "invalid match count")
    pairs = set()
    for row in rows:
        normalize_match(league, row)
        pairs.add((row["home"], row["away"]))
    teams = {home for home, away in pairs}
    require(pairs == {(h, a) for h in teams for a in teams if h != a}
            and len(pairs) == len(rows), "incomplete fixture pairs")
    # Original Ligue1 archive has no acquisition time. Never use filesystem mtime.
    stamp = manifest.get("fetched_utc")
    if stamp is None and league == "Ligue1":
        fetched = datetime.min.replace(tzinfo=timezone.utc)
    else:
        fetched = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        require(fetched.tzinfo is not None, "timezone missing")
        fetched = fetched.astimezone(timezone.utc)
    return fetched, path, manifest, calendar


def load_archive(league, *, cutoff=None):
    import logging
    from datetime import timezone
    limit = cutoff or datetime.now(timezone.utc)
    require(limit.tzinfo is not None, "timezone missing")
    directory = BASE / (DIRECTORIES[league] + "_season")
    candidates = []
    for path in directory.iterdir():
        if not path.is_dir() or path.name.startswith(".") or path.is_symlink():
            continue
        try:
            item = _calendar_candidate(league, path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, OverflowError) as exc:
            logging.getLogger(__name__).warning("Rejected %s archive %s: %s", league, path.name, exc)
            continue
        if item[0] <= limit:
            candidates.append(item)
    require(candidates, f"{league}: no valid calendar archive")
    latest = max(candidates, key=lambda item: item[0])
    require(sum(item[0] == latest[0] for item in candidates) == 1,
            f"{league}: ambiguous latest calendar")
    return latest[1:]

def normalize_match(league, row):

    require(
        isinstance(row, dict),
        f"{league}: invalid match record",
    )

    home = row.get("home")
    away = row.get("away")

    require(
        isinstance(home, str)
        and isinstance(away, str)
        and bool(home.strip())
        and bool(away.strip())
        and home != away,
        f"{league}: invalid teams",
    )

    if league == "Ligue1":

        match_id = row.get("match_id")
        round_number = row.get("round")

        # Ligue 1 calendar identities are separate
        # from the provider schedule.
        #
        # This adapter does not infer a kickoff.

        match_date = None

        kickoff_candidate = None

        schedule_status = (
            row.get("fixture_status")
        )

    else:

        round_number = row.get("gameweek")

        match_date = row.get("date")

        kickoff_candidate = row.get(
            "kickoff_utc"
        )

        schedule_status = row.get(
            "schedule_status",
            row.get("status"),
        )

        if league == "EPL":

            # The official EPL calendar has no
            # permanent provider fixture ID.
            #
            # The directed home/away pair is
            # unique within a double round-robin.
            #
            # This is an adapter-local identity,
            # not an official fixture identifier.

            match_id = (
                "epl-2026-27:"
                + home
                + ":"
                + away
            )

        else:

            match_id = row.get("id")

    require(
        match_id is not None
        and bool(str(match_id).strip()),
        f"{league}: missing match identity",
    )

    if match_date is not None:

        require(
            isinstance(match_date, str),
            f"{league}: invalid date type",
        )

        date.fromisoformat(match_date)

    if kickoff_candidate is not None:

        require(
            isinstance(kickoff_candidate, str),
            f"{league}: invalid kickoff type",
        )

        parsed = datetime.fromisoformat(
            kickoff_candidate.replace(
                "Z",
                "+00:00",
            )
        )

        require(
            parsed.tzinfo is not None,
            f"{league}: kickoff has no timezone",
        )

    return {
        "competition": league,
        "season": "2026/27",
        "match_id": str(match_id),
        "home": home,
        "away": away,
        "round": round_number,
        "date": match_date,
        "kickoff_candidate_utc": (
            kickoff_candidate
        ),
        "kickoff_verified": False,
        "schedule_status": schedule_status,
    }



def select_leagues(leagues=None):
    if leagues is None:
        return tuple(EXPECTED)

    if isinstance(leagues, str):
        raise ValueError("Expected a sequence of leagues")

    selected = tuple(leagues)

    if not selected:
        raise ValueError("Empty league selection")

    if any(not isinstance(x, str) or x not in EXPECTED
           for x in selected):
        raise ValueError("Unknown league")

    if len(selected) != len(set(selected)):
        raise ValueError("Duplicate league")

    return tuple(x for x in EXPECTED if x in selected)


def expected_total(leagues=None):
    return sum(EXPECTED[x] for x in select_leagues(leagues))


def load_all(leagues=None):

    leagues = select_leagues(leagues)

    all_matches = []

    archives = {}

    for league in leagues:

        archive, manifest, calendar = (
            load_archive(league)
        )

        if league == "Bundesliga":
            import football_europe_bundesliga_monitor_v2 as monitor
            latest = monitor.load_previous_observation()[0]
            require(archive.name == monitor.INITIAL_ID and monitor.load_calendar(monitor.dataset_id(latest)) == latest,
                    "Unreviewed Bundesliga calendar")
            calendar = latest

        normalized = [
            normalize_match(league, row)
            for row in calendar["matches"]
        ]

        require(
            len(normalized) == EXPECTED[league],
            f"{league}: normalization count mismatch",
        )

        keys = [
            match["match_id"]
            for match in normalized
        ]

        require(
            len(keys) == len(set(keys)),
            f"{league}: duplicate match IDs",
        )

        all_matches.extend(normalized)

        archives[league] = {
            "archive": archive.name,
            "schema": calendar["schema"],
            "matches": len(normalized),
        }

    global_keys = [
        (
            match["competition"],
            match["match_id"],
        )
        for match in all_matches
    ]

    require(
        len(global_keys) == len(set(global_keys)),
        "Global match identities are not unique",
    )

    require(
        len(all_matches) == expected_total(leagues),
        "Unexpected European match total",
    )

    return all_matches, archives


def main():

    print("=== BUBUS EUROPE ADAPTER V1 ===")

    print("MODE: READ ONLY / OFFLINE")

    matches, archives = load_all()

    print("\n=== CHAMPIONSHIPS ===")

    for league, info in archives.items():

        print(
            f"{league:12s}",
            "matches:",
            info["matches"],
        )

        print(
            "  Archive:",
            info["archive"],
        )

        print(
            "  Schema:",
            info["schema"],
        )

    print("\n=== TOTALS ===")

    counts = Counter(
        match["competition"]
        for match in matches
    )

    print("Total matches:", len(matches))

    print(
        "League counts:",
        dict(counts),
    )

    print(
        "Unique match identities:",
        len(set(
            (
                match["competition"],
                match["match_id"],
            )
            for match in matches
        )),
    )

    print(
        "Kickoffs verified:",
        sum(
            match["kickoff_verified"]
            for match in matches
        ),
    )

    print("\n=== SAMPLE MATCHES ===")

    for league in EXPECTED:

        sample = next(
            match
            for match in matches
            if match["competition"] == league
        )

        print()
        print(league)

        print(
            json.dumps(
                sample,
                ensure_ascii=False,
                indent=2,
            )
        )

    print("\n=== FINAL STATUS ===")

    print("CALENDAR NORMALIZATION: PASSED")
    print("MATCH COUNTS: PASSED")
    print("MATCH IDENTITIES: UNIQUE")
    print("KICKOFF VERIFICATION: NOT PERFORMED")
    print("ARCHIVE INTEGRITY: NOT AUDITED IN V1")
    print("STATES: NOT LOADED")
    print("NO NETWORK REQUESTS")
    print("NO DATABASE WRITES")
    print("NO FORECASTS CREATED")


if __name__ == "__main__":
    main()
