#!/usr/bin/env python3
"""Conservative scoreboard-to-goal matching."""

import argparse
import json
import re
from pathlib import Path


def score_value(value):
    if type(value) is int and 0 <= value <= 30:
        return value

    if isinstance(value, str) and re.fullmatch(r'\d{1,2}', value):
        number = int(value)
        if number <= 30:
            return number

    return None


def clock_value(value):
    if not isinstance(value, str):
        return None

    match = re.fullmatch(r'(\d{1,3}):([0-5]\d)', value)

    if not match:
        return None

    return int(match[1]) * 60 + int(match[2])


def match_clip(clip, goals, home_codes, away_codes):
    candidates = []

    for goal in goals:
        target = goal["minute"] * 60
        hits = []

        for observation in clip.get("observations", []):
            result = observation.get("result") or {}

            if not isinstance(result, dict) or result.get("visible") is not True:
                continue

            home = str(result.get("home_team") or "").strip().upper()
            away = str(result.get("away_team") or "").strip().upper()

            if home not in home_codes or away not in away_codes:
                continue

            score = (
                score_value(result.get("home_score")),
                score_value(result.get("away_score")),
            )

            if score not in (
                tuple(goal["before"]),
                tuple(goal["after"]),
            ):
                continue

            clock = clock_value(result.get("clock"))

            if clock is None:
                continue

            if not target - 90 <= clock <= target + 20:
                continue

            hits.append({
                "frame": observation["second"],
                "clock": clock,
                "score": score,
            })

        if hits:
            candidates.append((goal, hits))

    if len(candidates) != 1:
        return {
            "status": "AMBIGUOUS" if candidates else "UNRESOLVED",
            "post_id": clip["post_id"],
        }

    goal, hits = candidates[0]

    distinct_frames = len({h["frame"] for h in hits})
    distinct_clocks = len({h["clock"] for h in hits})

    coherent = any(
        b["frame"] - a["frame"] >= 2
        and b["clock"] > a["clock"]
        and sum(b["score"]) >= sum(a["score"])
        and abs(
            (b["clock"] - a["clock"])
            - (b["frame"] - a["frame"])
        ) <= 2
        for a in hits for b in hits
    )

    confirmed = (
        distinct_frames >= 2
        and distinct_clocks >= 2
        and coherent
    )

    return {
        "post_id": clip["post_id"],
        "sha256": clip.get("sha256"),
        "status": (
            "SCOREBOARD_MATCH"
            if confirmed else
            "NEEDS_MORE_EVIDENCE"
        ),
        "message_id": goal["message_id"],
        "minute": goal["minute"],
        "player": goal["player"],
        "score_before": goal["before"],
        "score_after": goal["after"],
        "supporting_frames": distinct_frames,
        "clock_coherent": coherent,
        "evidence": hits,
    }


def match_album(report, timeline):
    results = [
        match_clip(
            clip,
            timeline["goals"],
            set(timeline["home_codes"]),
            set(timeline["away_codes"]),
        )
        for clip in report["clips"]
    ]

    for item in results:
        message = item.get("message_id")

        if message is not None and sum(
            other.get("message_id") == message
            for other in results
        ) > 1:
            item["status"] = "DUPLICATE_TARGET"

    return results


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--report", required=True)
    parser.add_argument("--timeline", required=True)
    parser.add_argument("--output", required=True)

    args = parser.parse_args()

    report = json.loads(Path(args.report).read_text())
    timeline = json.loads(Path(args.timeline).read_text())

    results = match_album(report, timeline)

    for result in results:
        print(json.dumps(result, ensure_ascii=False))

    Path(args.output).write_text(
        json.dumps(results, ensure_ascii=False, indent=2)
        + "\n"
    )

    print("\n=== SUMMARY ===")

    for status in sorted({r["status"] for r in results}):
        print(status, sum(r["status"] == status for r in results))

    print("TELEGRAM MODIFIED: NO")
    print("DATABASE MODIFIED: NO")


if __name__ == "__main__":
    main()
