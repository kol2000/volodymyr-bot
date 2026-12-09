#!/usr/bin/env python3
"""Restricted telemetry export and acknowledged retention."""

import json
import sqlite3
import re
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "state" / "inference.sqlite3"

LIMIT = 1000


def main():
    command = __import__("os").environ.get(
        "SSH_ORIGINAL_COMMAND", ""
    ).strip()

    if command in ("retention-candidates", "retention-prune"):
        import os

        action = {
            "retention-candidates": "candidates",
            "retention-prune": "prune",
        }[command]

        os.execv(
            sys.executable,
            [
                sys.executable,
                str(ROOT / "scripts/telemetry_retention.py"),
                action,
            ],
        )

    match = re.fullmatch(
        r"export(?: ([0-9]{1,18}))?",
        command,
    )

    if not match:
        print("Command not permitted", file=sys.stderr)
        return 2

    after = int(match.group(1) or 0)

    if not DB_PATH.exists():
        print(json.dumps({
            "schema_version": 1,
            "source": "bubus",
            "events": [],
            "next_cursor": after,
            "has_more": False,
        }))
        return 0

    with sqlite3.connect(
        DB_PATH.resolve().as_uri() + "?mode=ro",
        uri=True,
        timeout=3,
    ) as db:

        db.row_factory = sqlite3.Row

        rows = db.execute("""
            SELECT
                cursor_id,
                event_id,
                created,
                task,
                route,
                model,
                status,
                http_code,
                error_type,
                done_reason,
                threads,
                metrics
            FROM inference_events
            WHERE cursor_id > ?
            ORDER BY cursor_id
            LIMIT ?
        """, (after, LIMIT + 1)).fetchall()

    events = []

    for row in rows[:LIMIT]:
        event = dict(row)
        event["metrics"] = json.loads(event["metrics"])
        events.append(event)

    print(json.dumps({
        "schema_version": 1,
        "source": "bubus",
        "events": events,
        "next_cursor": (
            events[-1]["cursor_id"]
            if events else after
        ),
        "has_more": len(rows) > LIMIT,
    }, ensure_ascii=False, allow_nan=False))

    return 0


if __name__ == "__main__":
    sys.exit(main())
