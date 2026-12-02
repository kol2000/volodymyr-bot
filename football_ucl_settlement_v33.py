#!/usr/bin/env python3
"""Transfer verified UCL regulation results into forecast journal."""

import argparse
import json
import re
import sqlite3

from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

import forecast_service as service
import football_ucl_soccer365_mapping_v31 as mapping

DB = Path("state/football_forward/forward_v14.sqlite3")

LEDGER = Path(
    "state/football_expansion/ucl_ledger_mapping.json"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def make_result(record, row, now):

    fid, gh, ga, source, recorded, fixture_source = row

    service.validate(record)

    require(
        record["method"] == "ucl_poisson_elo",
        "Unexpected forecast model",
    )

    require(
        record["kind"] == "champions_league",
        "Unexpected competition",
    )

    require(
        record["round"] in (6, 7, 8),
        "Unsupported UCL round",
    )

    require(
        fixture_source.startswith("UEFA "),
        "Uncertified fixture",
    )

    require(
        all(type(v) is int and 0 <= v <= 30
            for v in (gh, ga)),
        "Invalid final score",
    )

    require(
        source.startswith("UEFA ")
        and "; ESPN " in source
        and "dual-source final" in source
        and ">=30m repeated observation" in source
        and ">=12h after kickoff" in source,
        "Unverified result provenance",
    )

    require(
        re.search(
            r"\bround=" + str(record["round"]) + r"\b",
            source,
        ) is not None,
        "Result round mismatch",
    )

    require(
        re.search(r"\bsha256=[a-f0-9]{64}\b", source)
        is not None,
        "Missing UEFA checksum",
    )

    require(
        re.search(r"\bevent_id=\d+\b", source)
        is not None,
        "Missing ESPN event",
    )

    require(
        re.search(
            r"\bscoreboard_sha256="
            r"[a-f0-9]{64}(?:,[a-f0-9]{64})*(?:;|$)",
            source,
        ) is not None,
        "Missing ESPN checksum",
    )

    recorded_at = datetime.fromisoformat(recorded)

    kickoff = datetime.fromtimestamp(
        record["kickoff"], timezone.utc
    )

    require(
        recorded_at.tzinfo is not None
        and kickoff + timedelta(hours=12)
        <= recorded_at <= now,
        "Invalid result registration time",
    )

    score = [gh, ga]

    return dict(
        match_id=record["match_id"],
        competition=record["competition"],
        score_90=score,
        actual=0 if gh > ga else 2 if gh < ga else 1,
        forecast_sha256=service.checksum(record),
        source=source,
        checked=now.timestamp(),
        sqlite_fixture_id=fid,
        result_recorded_utc=recorded,
        verification="UEFA+ESPN",
    )


def check_existing(path, expected):

    saved = json.loads(path.read_text())

    for key in (
        "match_id", "competition", "score_90",
        "actual", "forecast_sha256",
        "source", "sqlite_fixture_id",
        "verification",
    ):
        require(
            saved.get(key) == expected[key],
            "Result conflict: " + path.name,
        )


def run(write=False, folder=service.JOURNAL,
        db=DB, ledger_path=LEDGER, now=None):

    now = now or datetime.now(timezone.utc)
    folder = Path(folder)

    ledger = json.loads(
        Path(ledger_path).read_text()
    )

    counts = Counter()

    with sqlite3.connect(
        Path(db).resolve().as_uri() + "?mode=ro",
        uri=True,
    ) as conn:

        conn.execute("PRAGMA query_only=ON")

        for path in sorted(
            (folder / "observations").glob("*.json")
        ):

            record = service.read_observation(path)

            if record["method"] != "ucl_poisson_elo":
                continue

            counts["forecasts"] += 1

            require(
                path.stem == service.identity(record),
                "Forecast identity mismatch",
            )

            try:

                raw_home = mapping.canonical_team(
                    record["home"]
                )
                raw_away = mapping.canonical_team(
                    record["away"]
                )

                kickoff = datetime.fromtimestamp(
                    record["kickoff"], timezone.utc
                ).isoformat(timespec="seconds")

                rows = conn.execute(
                    """SELECT f.id,
                              r.home_goals,
                              r.away_goals,
                              r.result_source,
                              r.recorded_utc,
                              f.fixture_source
                       FROM fixtures f
                       LEFT JOIN results r
                           ON r.fixture_id=f.id
                       WHERE f.competition='UCL'
                         AND f.kickoff_utc=?
                         AND f.home=?
                         AND f.away=?""",
                    (
                        kickoff,
                        ledger[raw_home] or raw_home,
                        ledger[raw_away] or raw_away,
                    ),
                ).fetchall()

                require(
                    len(rows) == 1,
                    "Missing or ambiguous SQLite fixture",
                )

                row = rows[0]

                if row[1] is None:
                    counts["pending"] += 1
                    continue

                result = make_result(record, row, now)

                target = (
                    folder / "results"
                    / (service.identity(record) + ".json")
                )

                if target.exists():

                    check_existing(target, result)
                    counts["existing"] += 1

                elif write:

                    if service.write_once(target, result):
                        counts["recorded"] += 1
                    else:
                        check_existing(target, result)
                        counts["existing"] += 1

                else:

                    counts["ready"] += 1

            except (ValueError, KeyError, TypeError) as error:

                counts["blocked"] += 1

                print(
                    "BLOCKED:",
                    record["match_id"],
                    str(error),
                )

    print("UCL SETTLEMENT:", dict(counts))
    print("MODE:", "WRITE" if write else "READ ONLY")

    return counts


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--write", action="store_true"
    )

    args = parser.parse_args()

    stats = run(write=args.write)

    raise SystemExit(1 if stats["blocked"] else 0)
