#!/usr/bin/env python3
"""Synchronize certified UCL fixtures into the result ledger."""

import argparse
import hashlib
import json
import sqlite3

from datetime import datetime, timezone, timedelta
from pathlib import Path

import football_ucl_adapter_v31 as adapter
import football_ucl_forward_v23 as v23
import football_forward_ucl_v15 as v15
import football_ucl_results_v22 as v22


LEDGER_MAPPING = Path(
    "state/football_expansion/ucl_ledger_mapping.json"
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def prepare(now):

    metadata = json.loads(adapter.META.read_text())

    fetched = datetime.fromisoformat(
        metadata["fetched_utc"]
    )

    require(
        timedelta(0) <= now-fetched <= timedelta(hours=2),
        "UEFA cache is stale",
    )

    require(
        metadata["source_url"] == v15.UEFA,
        "Unexpected UEFA source",
    )

    digest = hashlib.sha256(
        adapter.HTML.read_bytes()
    ).hexdigest()

    require(
        digest == metadata["sha256"],
        "UEFA checksum mismatch",
    )

    calendar, verified_digest = v23.certified_calendar(
        adapter.HTML,
        v15.SNAPSHOT / "UCL_fixtures_2627.csv",
        6,
    )

    require(
        verified_digest == digest,
        "Calendar changed",
    )

    mapping = json.loads(LEDGER_MAPPING.read_text())

    rows = []

    for rnd in (6, 7, 8):

        require(
            len(calendar[rnd]) == 18,
            "Incomplete official round",
        )

        for kickoff, home, away in calendar[rnd]:

            if kickoff <= now:
                continue

            rows.append(dict(
                competition="UCL",
                kickoff_utc=kickoff.isoformat(
                    timespec="seconds"
                ),
                home=mapping[home] or home,
                away=mapping[away] or away,
                fixture_source=(
                    f"UEFA V32 certified round={rnd} "
                    f"sha256={digest}"
                ),
                registered_utc=now.isoformat(),
                round=rnd,
            ))

    keys = [
        (
            r["kickoff_utc"],
            r["home"],
            r["away"],
        )
        for r in rows
    ]

    require(
        len(keys) == len(set(keys)),
        "Duplicate certified fixtures",
    )

    return calendar, mapping, rows


def run(write=False):

    now = datetime.now(timezone.utc)

    calendar, mapping, rows = prepare(now)

    db = adapter.DB.resolve()

    uri = db.as_uri() + (
        "?mode=rw" if write else "?mode=ro"
    )

    with sqlite3.connect(uri, uri=True, timeout=30) as conn:

        conn.execute("PRAGMA foreign_keys=ON")

        if write:
            conn.execute("BEGIN IMMEDIATE")

        v22.registered_fixtures(
            conn, calendar, mapping
        )

        counts = dict(new=0, existing=0)

        for row in rows:

            existing = conn.execute(
                """SELECT id, fixture_source
                   FROM fixtures
                   WHERE competition=?
                     AND kickoff_utc=?
                     AND home=?
                     AND away=?""",
                (
                    row["competition"],
                    row["kickoff_utc"],
                    row["home"],
                    row["away"],
                ),
            ).fetchone()

            if existing:

                require(
                    existing[1].startswith("UEFA "),
                    "Existing fixture has invalid provenance",
                )

                counts["existing"] += 1
                continue

            counts["new"] += 1

            print(
                "NEW FIXTURE:",
                row["round"],
                row["kickoff_utc"],
                row["home"],
                "—",
                row["away"],
            )

            if write:

                conn.execute(
                    """INSERT INTO fixtures (
                           competition,
                           kickoff_utc,
                           home,
                           away,
                           fixture_source,
                           registered_utc
                       ) VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        row["competition"],
                        row["kickoff_utc"],
                        row["home"],
                        row["away"],
                        row["fixture_source"],
                        row["registered_utc"],
                    ),
                )

        if write:

            v22.registered_fixtures(
                conn, calendar, mapping
            )

            conn.commit()

    print("SUMMARY:", counts)
    print("MODE:", "WRITE" if write else "READ ONLY")
    print("NO FORECAST CHANGES")

    return counts


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--write", action="store_true"
    )

    args = parser.parse_args()

    run(write=args.write)
