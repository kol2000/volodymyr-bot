#!/usr/bin/env python3
"""Restore individually verified clips from a match album."""

import argparse
import hashlib
import json
import sqlite3
import time

from pathlib import Path
from datetime import datetime
from unittest.mock import patch

import attach_goal_video as attach

from common import CONFIG
from goal_videos import Clip, fetch_public
from live_football import PREFIX, MOSCOW
from attach_match_album import (
    album, refresh_match, confirm_caption,
    download_album_clip
)
from recover_goal_videos import attach_confirmed_timeline
from replay_goal_videos import jobs_for_posts
from album_goal_matcher import match_album

DB = Path("state/bot.sqlite3").resolve()


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--analysis", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--reviewed",
        help="Comma-separated manually reviewed child IDs"
    )

    args = parser.parse_args()
    root = Path(args.analysis)

    report_path = root / "report_enriched.json"

    if not report_path.exists():
        report_path = root / "report.json"

    report = json.loads(report_path.read_text())
    timeline = json.loads(
        (root / "timeline.json").read_text()
    )

    results = match_album(report, timeline)

    source = report["source"]
    channel, number = source.split("/")
    number = int(number)

    require(channel == "idmanvideo", "Unsupported channel")

    reviewed = {
        int(v) for v in (args.reviewed or "").split(",")
        if v.strip()
    }

    require(
        len(results) == len(timeline["goals"]),
        "Incomplete album or timeline"
    )

    require(
        all(r["status"] == "SCOREBOARD_MATCH" for r in results),
        "Incomplete or ambiguous scoreboard evidence"
    )

    require(
        len({r["message_id"] for r in results}) == len(results),
        "Duplicate target"
    )

    with sqlite3.connect(
        DB.as_uri() + "?mode=ro", uri=True
    ) as db:

        chat = attach.setting(db, "chat_id")

        selected = {
            s["id"]: s
            for s in attach.setting(
                db, PREFIX + "fnk_selection", []
            )
        }

        album_trial = db.execute("""
            SELECT message_id,status
            FROM match_album_trials
            WHERE chat_id=? AND source=?
        """, (chat, source)).fetchone()

        require(
            album_trial and album_trial[1] == "attached",
            "Original album not confirmed"
        )

        used = {
            r[0] for r in db.execute("""
                SELECT post FROM goal_video_used
                WHERE chat_id=?
            """, (chat,))
        }

        records = {}

        for item in results:
            mid = item["message_id"]

            row = db.execute("""
                SELECT j.match_id,j.created,
                       j.payload,j.status,
                       COALESCE(m.body,m.text)
                FROM goal_video_jobs j
                JOIN messages m
                  USING(chat_id,message_id)
                WHERE j.chat_id=?
                  AND j.message_id=?
                  AND m.human=0
            """, (chat, mid)).fetchone()

            require(row is not None, f"Missing post {mid}")
            records[mid] = row

    match_ids = {row[0] for row in records.values()}

    require(len(match_ids) == 1, "Different matches")

    match_id = next(iter(match_ids))
    sel = dict(selected[match_id])

    sel["clock"] = datetime.fromtimestamp(
        sel["kickoff"], MOSCOW
    ).strftime("%H:%M")

    match = refresh_match(
        sel, retained_max_age=7*86400
    )

    require(match.id == match_id, "Match ID changed")
    require(match.status == "finished", "Match unfinished")

    if not match.goals:
        match = attach_confirmed_timeline(
            match, sel, DB, chat, time.time()
        )

    final_score = (match.home_score, match.away_score)

    require(
        len(match.goals) == sum(final_score),
        "Incomplete goal timeline"
    )

    require(
        len(match.goals) == len(results),
        "Album size does not match goals"
    )

    html = fetch_public(
        f"https://t.me/s/{channel}?before={number+1}"
    )

    text, stamp, items = album(html, source)

    require(
        text.strip() == report["caption"].strip(),
        "Album caption changed"
    )

    confirm_caption(
        text, match.home, match.away, final_score
    )

    require(
        match.kickoff <= stamp <= match.kickoff + 12*3600,
        "Album publication outside match window"
    )

    urls = dict(items)

    require(
        set(urls) == {r["post_id"] for r in results},
        "Album composition changed"
    )

    plans = []

    for item in results:
        mid = item["message_id"]
        child = item["post_id"]

        _, created, raw, status, original = records[mid]

        if status == "attached":
            print(mid, "ALREADY ATTACHED")
            continue

        require(
            status == "cancelled",
            f"Unexpected state {mid}: {status}"
        )

        old = json.loads(raw)

        jobs = jobs_for_posts(
            match, [(mid, created, original)]
        )

        require(len(jobs) == 1, f"Ambiguous goal {mid}")

        job = jobs[0]
        job["match_url"] = match.url

        goal = job["goal"]

        require(
            tuple(goal["score"]) ==
            tuple(old["goal"]["score"]) ==
            tuple(item["score_after"]),
            "Goal score changed"
        )

        for key in ("minute", "player", "kind"):
            require(
                goal[key] == old["goal"][key],
                f"Goal {key} changed"
            )

        from goal_videos import minute_values

        require(
            minute_values(goal["minute"]) == {item["minute"]},
            "Recognized minute mismatch"
        )

        clip = Clip(
            channel, child, stamp, text, urls[child]
        )

        require(
            clip.link not in used,
            f"Clip already used: {clip.link}"
        )

        require(
            bool(item.get("sha256")),
            "Missing analyzed file hash"
        )

        day = datetime.fromtimestamp(
            match.kickoff, MOSCOW
        ).date()

        plans.append((item, job, clip, original, day))

        print(
            "VERIFIED:", child,
            "->", mid,
            goal["score"],
            goal["minute"],
            goal["player"],
            flush=True
        )

    print("TOTAL VERIFIED:", len(plans))

    if not plans:
        return

    if args.apply:
        require(
            all(p[0]["post_id"] in reviewed for p in plans),
            "Manual content review required"
        )

    for item, job, clip, original, day in plans:

        child = item["post_id"]
        mid = item["message_id"]

        if args.apply:
            data = download_album_clip(
                clip.url, f"{channel}/{child}"
            )

            require(
                hashlib.sha256(data).hexdigest() ==
                item["sha256"],
                f"Video bytes changed: {child}"
            )

            original_fetch = attach.fetch_public

            def checked_fetch(url, video=False):
                if video and url == clip.url:
                    return data
                return original_fetch(url, video=video)

            with patch.object(
                attach, "fetch_public", checked_fetch
            ):
                result = attach.run(
                    day=day,
                    path=DB,
                    config_path=CONFIG,
                    message_id=mid,
                    source_post=f"{channel}/{child}",
                    apply=True,
                    prepared=(
                        match, job, sel, clip, original
                    ),
                    resume_cancelled=True
                )

            del data

        else:
            result = attach.run(
                day=day,
                path=DB,
                config_path=CONFIG,
                message_id=mid,
                source_post=f"{channel}/{child}",
                apply=False,
                prepared=(
                    match, job, sel, clip, original
                ),
                resume_cancelled=True
            )

        if result != 0:
            raise SystemExit(result)

    print("RECOVERY COMPLETE" if args.apply
          else "DRY RUN COMPLETE")


if __name__ == "__main__":
    main()
