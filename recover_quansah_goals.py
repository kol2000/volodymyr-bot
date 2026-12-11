#!/usr/bin/env python3
"""Recover two verified Quansah goals."""

import argparse
import json
import sqlite3
import time
from pathlib import Path
from datetime import datetime

import attach_goal_video as attach

from common import CONFIG
from goal_videos import (
    matches_goal, named, norm, scorer_named
)
from live_football import PREFIX, MOSCOW
from attach_match_album import refresh_match
from recover_goal_videos import attach_confirmed_timeline
from replay_goal_videos import channel_history, jobs_for_posts

PATH = Path("state/bot.sqlite3").resolve()

TARGETS = {
    1214401: 8330,
    1214406: 8331
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    now = time.time()

    with sqlite3.connect(
        PATH.as_uri() + "?mode=ro", uri=True
    ) as db:

        chat = attach.setting(db, "chat_id")

        selected = {
            s["id"]: s
            for s in attach.setting(
                db, PREFIX + "fnk_selection", []
            )
        }

        rows = db.execute("""
            SELECT j.message_id, j.match_id,
                   j.created, j.payload, j.status,
                   COALESCE(m.body,m.text)
            FROM goal_video_jobs j
            JOIN messages m USING(chat_id,message_id)
            WHERE j.chat_id=? AND m.human=0
              AND j.message_id IN (1214401,1214406)
            ORDER BY j.message_id
        """, (chat,)).fetchall()

        used = {
            r[0] for r in db.execute("""
                SELECT post FROM goal_video_used
                WHERE chat_id=?
            """, (chat,))
        }

    assert len(rows) == 2

    plans = []
    matches = {}

    for mid, match_id, created, raw, status, original in rows:

        if status == "attached":
            print(mid, "ALREADY ATTACHED")
            continue

        assert status == "cancelled", (mid, status)

        old = json.loads(raw)
        sel = dict(selected[match_id])

        sel["clock"] = datetime.fromtimestamp(
            sel["kickoff"], MOSCOW
        ).strftime("%H:%M")

        if match_id not in matches:
            match = refresh_match(
                sel, retained_max_age=7*86400
            )

            assert match.status == "finished"

            if not match.goals:
                match = attach_confirmed_timeline(
                    match, sel, PATH, chat, now
                )

            matches[match_id] = match

        match = matches[match_id]

        assert match.id == match_id
        assert match.status == "finished"
        assert (match.home_score, match.away_score) == (4, 0)
        assert len(match.goals) == 4

        jobs = jobs_for_posts(
            match, [(mid, created, original)]
        )

        assert len(jobs) == 1

        job = jobs[0]
        job["match_url"] = match.url

        assert tuple(job["goal"]["score"]) == tuple(old["goal"]["score"]), (
            "score mismatch",
            job["goal"]["score"],
            old["goal"]["score"]
        )

        for key in ("minute", "player", "kind"):
            assert job["goal"][key] == old["goal"][key], (
                key,
                job["goal"][key],
                old["goal"][key]
            )

        day = datetime.fromtimestamp(
            match.kickoff, MOSCOW
        ).date()

        plans.append(
            (mid, match, job, sel, original, day)
        )

    if not plans:
        print("ALL TARGETS ALREADY ATTACHED")
        return

    clips = channel_history(
        "idmanvideo", plans[0][-1], pages=4
    )

    verified = []

    for mid, match, job, sel, original, day in plans:

        found = [
            c for c in clips
            if c.post_id == TARGETS[mid]
        ]

        assert len(found) == 1

        clip = found[0]
        text = norm(clip.text)

        assert named(text, job["home"])
        assert named(text, job["away"])
        assert scorer_named(text, job["goal"]["player"])
        assert matches_goal(clip, job, time.time())
        assert clip.link not in used

        assert sum(
            matches_goal(clip, other[2], time.time())
            for other in plans
        ) == 1

        verified.append(
            (mid, match, job, sel, clip, original, day)
        )

        print("VERIFIED:", mid, clip.link)

    print("TOTAL VERIFIED:", len(verified))

    for mid, match, job, sel, clip, original, day in verified:

        result = attach.run(
            day=day,
            path=PATH,
            config_path=CONFIG,
            message_id=mid,
            source_post=f"idmanvideo/{clip.post_id}",
            apply=args.apply,
            prepared=(match, job, sel, clip, original),
            resume_cancelled=True
        )

        if result != 0:
            raise SystemExit(result)


if __name__ == "__main__":
    main()
