#!/usr/bin/env python3
"""Read-only certified UCL history and schedule adapter."""

import hashlib
import json
import sqlite3

from datetime import datetime, timedelta, timezone
from pathlib import Path

import football_forward_ucl_v15 as v15
import football_ucl_forward_v23 as v23


DB = Path("state/football_forward/forward_v14.sqlite3")
HTML = Path("state/football_forward/uefa_latest.html")
META = Path("state/football_forward/uefa_latest_v24.json")


def require(condition, message):

    if not condition:
        raise ValueError(message)


def sha(path):

    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(round_no=6, now=None):

    now = now or datetime.now(timezone.utc)

    require(now.tzinfo is not None, "Timezone required")
    require(round_no in (6, 7, 8), "Unsupported round")

    metadata = json.loads(META.read_text())

    fetched = datetime.fromisoformat(metadata["fetched_utc"])

    require(
        fetched.tzinfo is not None,
        "Invalid cache timezone",
    )

    require(fetched <= now, "Future UEFA timestamp")
    if now - fetched > timedelta(hours=2):
        proof = json.loads(META.with_suffix('.espn.json').read_text())
        checked = datetime.fromisoformat(proof['checked'])
        require(proof['sha256'] == metadata['sha256'] and proof['count'] > 0
                and fetched <= checked <= now and now-checked <= timedelta(hours=2),
                "Missing fresh ESPN schedule confirmation")

    require(
        metadata["source_url"] == v15.UEFA,
        "Unexpected UEFA source",
    )

    html_sha = sha(HTML)

    require(
        html_sha == metadata["sha256"],
        "UEFA cache checksum mismatch",
    )

    calendar, digest = v23.certified_calendar(
        HTML,
        v15.SNAPSHOT / "UCL_fixtures_2627.csv",
        round_no,
    )

    require(
        digest == html_sha,
        "Calendar changed during validation",
    )

    mapping = json.loads(v15.MAPPING.read_text())

    history = v15.load_archives()

    with sqlite3.connect(
        DB.resolve().as_uri() + "?mode=ro",
        uri=True,
    ) as conn:

        conn.row_factory = sqlite3.Row

        conn.execute("PRAGMA query_only=ON")

        extra = v23.completed_prior_rounds(
            conn,
            calendar,
            round_no,
            mapping,
            now,
        )

    require(
        len(extra) == 18 * (round_no - 5),
        "Incomplete verified prior rounds",
    )

    history.extend(extra)

    keys = [
        (g.day, g.home, g.away)
        for g in history
    ]

    require(
        len(keys) == len(set(keys)),
        "Duplicate historical fixtures",
    )

    require(
        all(
            g.day <= now.date()
            and 0 <= g.gh <= 30
            and 0 <= g.ga <= 30
            for g in history
        ),
        "Invalid historical result",
    )

    fixtures = []

    for kickoff, home, away in calendar[round_no]:

        if kickoff <= now:
            continue

        fixtures.append(dict(
            round=round_no,
            kickoff_utc=kickoff.isoformat(),
            raw_home=home,
            raw_away=away,
            home=mapping[home] or home,
            away=mapping[away] or away,
        ))

    history.sort(
        key=lambda g: (g.day, g.home, g.away)
    )

    evidence = dict(
        schema="bubus_ucl_adapter_v31",
        round=round_no,
        html_sha256=html_sha,
        mapping_sha256=sha(v15.MAPPING),
        verified_prior_results=len(extra),
        history_count=len(history),
        history=[
            (
                g.day.isoformat(),
                g.home,
                g.away,
                g.gh,
                g.ga,
                g.source,
            )
            for g in history
        ],
        fixtures=fixtures,
    )

    snapshot_id = hashlib.sha256(
        json.dumps(
            evidence,
            ensure_ascii=False,
            sort_keys=True,
        ).encode()
    ).hexdigest()

    return dict(
        snapshot_id=snapshot_id,
        history=history,
        fixtures=fixtures,
        verified_prior_results=len(extra),
        history_count=len(history),
        production_eligible=False,
    )


if __name__ == "__main__":

    snapshot = load()

    print("Snapshot:", snapshot["snapshot_id"])
    print("Historical matches:", snapshot["history_count"])
    print("Verified results:", snapshot["verified_prior_results"])
    print("Upcoming fixtures:", len(snapshot["fixtures"]))
    print("READ ONLY")
