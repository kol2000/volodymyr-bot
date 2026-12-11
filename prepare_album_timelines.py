#!/usr/bin/env python3
"""Build goal timelines from existing Bubus jobs."""

import json
import sqlite3
from pathlib import Path

from attach_goal_video import setting
from goal_videos import minute_values
from album_goal_matcher import match_album

DB = Path("state/bot.sqlite3").resolve()
ROOT = Path("state/album_analysis")

ALBUMS = {
    8301: {
        "posts": [1213922, 1213988],
        "home_codes": ["PSV"],
        "away_codes": ["ATM"],
        "final": [1, 1],
    },
    8303: {
        "posts": [1213923, 1213935, 1213954, 1213959],
        "home_codes": ["LEN"],
        "away_codes": ["BOD"],
        "final": [4, 0],
    },
    8326: {
        "posts": [1214331, 1214362, 1214376, 1214381],
        "home_codes": ["BHA"],
        "away_codes": ["MON"],
        "final": [2, 2],
    },
}


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def prepare(db, chat, album_id, spec):
    root = ROOT / str(album_id)
    report = json.loads(
        (root / "report_enriched.json").read_text()
    )

    require(
        report["source"] == f"idmanvideo/{album_id}",
        "Wrong album source"
    )

    goals = []
    identities = set()
    states = {}

    for mid in spec["posts"]:
        row = db.execute("""
            SELECT match_id, payload, status
            FROM goal_video_jobs
            WHERE chat_id=? AND message_id=?
        """, (chat, mid)).fetchone()

        require(row is not None, f"Missing job {mid}")

        match_id, raw, status = row
        job = json.loads(raw)
        goal = job["goal"]

        identities.add((
            match_id,
            job["home"],
            job["away"],
            job["kickoff"]
        ))

        minutes = minute_values(goal["minute"])

        require(
            len(minutes) == 1,
            f"Invalid minute {mid}"
        )

        goals.append({
            "message_id": mid,
            "minute": next(iter(minutes)),
            "player": goal["player"],
            "after": list(goal["score"]),
        })

        states[mid] = status

    require(
        len(identities) == 1,
        "Goals belong to different matches"
    )

    _, home, away, _ = next(iter(identities))

    goals.sort(key=lambda g: sum(g["after"]))

    previous = [0, 0]

    for goal in goals:
        after = goal["after"]
        delta = tuple(
            a-b for a, b in zip(after, previous)
        )

        require(
            delta in ((1, 0), (0, 1)),
            "Incomplete score progression"
        )

        goal["before"] = previous.copy()
        previous = after.copy()

    require(
        previous == spec["final"],
        "Final score mismatch"
    )

    require(
        len(goals) == len(report["clips"]),
        "Album size mismatch"
    )

    timeline = {
        "home": home,
        "away": away,
        "home_codes": spec["home_codes"],
        "away_codes": spec["away_codes"],
        "goals": goals,
    }

    (root / "timeline.json").write_text(
        json.dumps(
            timeline,
            ensure_ascii=False,
            indent=2
        ) + "\n"
    )

    results = match_album(report, timeline)

    (root / "matches.json").write_text(
        json.dumps(
            results,
            ensure_ascii=False,
            indent=2
        ) + "\n"
    )

    print("\n" + "=" * 60)
    print("ALBUM:", album_id)
    print("MATCH:", home, "-", away)

    for result in results:
        mid = result.get("message_id")

        print(
            "VIDEO:", result["post_id"],
            "| POST:", mid,
            "| PLAYER:", result.get("player"),
            "| MINUTE:", result.get("minute"),
            "| FRAMES:", result.get("supporting_frames"),
            "| MATCH:", result["status"],
            "| JOB:", states.get(mid),
        )

    ready = all(
        r["status"] == "SCOREBOARD_MATCH"
        for r in results
    )

    print("ALL SCOREBOARDS MATCH:", ready)


with sqlite3.connect(
    DB.as_uri() + "?mode=ro", uri=True
) as db:

    chat = setting(db, "chat_id")

    for album_id, spec in ALBUMS.items():
        prepare(db, chat, album_id, spec)

print("\nDATABASE MODIFIED: NO")
print("TELEGRAM MODIFIED: NO")
