#!/usr/bin/env python3
"""Discover eligible albums and prepare vision recovery."""

import argparse
import json
import sqlite3
import time
import re
import subprocess
import sys

from pathlib import Path
from contextlib import closing

from attach_goal_video import setting
from goal_videos import KEY, minute_values
from live_football import PREFIX

ROOT = Path(__file__).resolve().parent
DB = ROOT / "state/bot.sqlite3"
ANALYSIS = ROOT / "state/album_analysis"

WINDOW = 7 * 86400
RETRY = 6 * 3600


def discover(path=DB, now=None):
    now = time.time() if now is None else now

    with closing(sqlite3.connect(
        Path(path).resolve().as_uri() + "?mode=ro",
        uri=True
    )) as db:

        chat = setting(db, "chat_id")

        if type(chat) is not int:
            return []

        if not setting(db, PREFIX + "enabled", False):
            return []

        if not setting(db, KEY + "enabled", True):
            return []

        if not setting(db, KEY + "catchup_enabled", False):
            return []

        if now < setting(db, "blocked_until", 0):
            return []

        selections = setting(
            db, PREFIX + "fnk_selection", []
        )

        albums = db.execute("""
            SELECT a.message_id, a.source,
                   COALESCE(m.body,m.text)
            FROM match_album_trials a
            JOIN messages m USING(chat_id,message_id)
            WHERE a.chat_id=?
              AND a.status='attached'
              AND m.human=0
              AND m.timestamp>=?
        """, (chat, now-WINDOW)).fetchall()

        jobs = db.execute("""
            SELECT j.message_id,j.match_id,
                   j.payload,j.status,j.expires,d.reason
            FROM goal_video_jobs j
            JOIN football_goal_posts p USING(chat_id,message_id,match_id)
            LEFT JOIN goal_video_diagnostics d USING(chat_id,message_id)
            WHERE j.chat_id=? AND j.created>=?
              AND CASE WHEN json_valid(p.payload)
                  THEN coalesce(json_extract(p.payload,'$.cancelled'),0)=0 ELSE 0 END
        """, (chat, now-WINDOW)).fetchall()

    grouped = {}

    for mid, match_id, raw, status, expires, reason in jobs:
        job = json.loads(raw)

        grouped.setdefault(match_id, []).append({
            "message_id": mid,
            "job": job,
            "status": status,
            "expires": expires,
            "eligible": (status == "cancelled" and expires <= now and reason in ("expired","waiting")),
        })

    result = []

    for final_mid, source, body in albums:

        if not re.fullmatch(r"idmanvideo/\d+", source):
            continue

        possible = []

        for selection in selections:

            if selection.get("status") != "finished":
                continue

            home = selection.get("home")
            away = selection.get("away")
            score = (
                selection.get("home_score"),
                selection.get("away_score")
            )

            if any(type(n) is not int for n in score):
                continue

            if not 2 <= sum(score) <= 10:
                continue

            header = (
                f"{home} — {away} · "
                f"{score[0]}:{score[1]}"
            )

            if header in (body or ""):
                possible.append(selection)

        if len(possible) != 1:
            continue

        selection = possible[0]
        rows = grouped.get(selection["id"], [])

        missing = [
            row for row in rows
            if row["eligible"]
        ]

        if not missing:
            continue

        goals = []

        for row in rows:
            goal = row["job"]["goal"]
            minutes = minute_values(goal["minute"])

            if len(minutes) != 1:
                break

            goals.append({
                "message_id": row["message_id"],
                "minute": next(iter(minutes)),
                "player": goal["player"],
                "after": list(goal["score"]),
                "status": row["status"],
                "eligible": row["eligible"],
            })

        if len(goals) != (
            selection["home_score"] +
            selection["away_score"]
        ):
            continue

        goals.sort(key=lambda g: sum(g["after"]))

        previous = [0, 0]
        valid = True

        for goal in goals:
            after = goal["after"]

            delta = tuple(
                a-b for a,b in zip(after,previous)
            )

            if delta not in ((1,0),(0,1)):
                valid = False
                break

            goal["before"] = previous.copy()
            previous = after.copy()

        if not valid:
            continue

        if previous != [
            selection["home_score"],
            selection["away_score"]
        ]:
            continue

        result.append({
            "source": source,
            "final_message_id": final_mid,
            "match_id": selection["id"],
            "kickoff": selection["kickoff"],
            "home": selection["home"],
            "away": selection["away"],
            "final_score": previous,
            "goals": goals,
            "missing": len(missing),
        })

    return result


def automatic(analyze=False):
    candidates = discover()
    from album_goal_delivery import enabled_since, excluded, process_reports, team_codes
    start = enabled_since(DB)
    candidates = [c for c in candidates if not excluded(DB, c['source'])
                  and (not start or c['kickoff'] >= start)]
    candidates.sort(key=lambda c: c['kickoff'], reverse=True)

    print(
        "Album goal recovery: candidates=",
        len(candidates),
        flush=True
    )

    for candidate in candidates:
        print(
            candidate["source"],
            candidate["home"],
            "-",
            candidate["away"],
            "missing=", candidate["missing"],
            flush=True
        )

    if not analyze:
        return

    for candidate in candidates:

        number = candidate["source"].split("/")[1]
        folder = ANALYSIS / number

        folder.mkdir(
            parents=True,
            exist_ok=True,
            mode=0o700
        )

        report = folder / "report_enriched.json"
        attempt = folder / "automatic_attempt.json"

        if report.exists() and not incomplete(report):
            continue

        if attempt.exists():
            previous = json.loads(attempt.read_text())

            if time.time() - previous["started"] < RETRY:
                continue

        attempt.write_text(json.dumps({
            "started": time.time(),
            "status": "analyzing"
        }))

        (folder / "automatic_candidate.json").write_text(
            json.dumps(
                candidate,
                ensure_ascii=False,
                indent=2
            ) + "\n"
        )

        try:
            subprocess.run([
                sys.executable,
                "-B", "-u",
                str(ROOT / "album_goal_recovery.py"),
                "--source", candidate["source"],
                "--output", str(folder)
            ], cwd=ROOT, timeout=600, check=True)

            from album_goal_recovery import enrich_scoreboards

            enrich_scoreboards(folder, codes=team_codes(candidate))

            attempt.write_text(json.dumps({
                "started": time.time(),
                "status": "analyzed"
            }))

        except Exception as error:
            attempt.write_text(json.dumps({
                "started": time.time(),
                "status": "failed",
                "error": type(error).__name__
            }))

            print(
                "Album vision error:",
                type(error).__name__,
                flush=True
            )

        # At most one new album per pass.
        break

    process_reports(candidates, ANALYSIS, DB)


def incomplete(path):
    try:
        clips = json.loads(path.read_text())['clips']
        return not clips or any(
            c.get('error') != 'duplicate_video' and
            (c.get('error') or not any(o.get('result') for o in c['observations']))
            for c in clips
        )
    except (ValueError, KeyError, TypeError):
        return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--analyze",
        action="store_true"
    )

    args = parser.parse_args()
    automatic(analyze=args.analyze)
