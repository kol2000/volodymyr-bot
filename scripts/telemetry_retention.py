#!/usr/bin/env python3
"""Delete only acknowledged telemetry older than 30 days."""

import json
import re
import sqlite3
import sys
import time

from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "state/inference.sqlite3"
RETENTION = 30 * 86400
LIMIT = 1000


def main():
    if len(sys.argv) != 2:
        raise ValueError("Invalid command")

    command = sys.argv[1]
    cutoff = time.time() - RETENTION

    if command == "candidates":
        with sqlite3.connect(
            DB.resolve().as_uri() + "?mode=ro",
            uri=True,
            timeout=10,
        ) as db:

            rows = db.execute("""
                SELECT cursor_id, event_id
                FROM inference_events
                WHERE created < ?
                ORDER BY cursor_id
                LIMIT ?
            """, (cutoff, LIMIT)).fetchall()

        print(json.dumps({
            "status": "ok",
            "candidates": [
                {"cursor_id": row[0], "event_id": row[1]}
                for row in rows
            ],
        }))
        return

    if command != "prune":
        raise ValueError("Command not permitted")

    raw = sys.stdin.buffer.read(256 * 1024 + 1)

    if len(raw) > 256 * 1024:
        raise ValueError("Payload too large")

    records = json.loads(raw)

    if not isinstance(records, list) or len(records) > LIMIT:
        raise ValueError("Invalid record list")

    pairs = set()

    for item in records:
        cursor = item["cursor_id"]
        event = item["event_id"]

        if type(cursor) is not int or not 1 <= cursor < 2**63:
            raise ValueError("Invalid cursor")

        if not isinstance(event, str) or not re.fullmatch(
            r"[0-9a-f]{32}", event
        ):
            raise ValueError("Invalid event ID")

        pairs.add((cursor, event))

    with sqlite3.connect(DB, timeout=10) as db:
        db.execute("BEGIN IMMEDIATE")

        before = db.execute(
            "SELECT COUNT(*) FROM inference_events"
        ).fetchone()[0]

        deleted = 0

        for cursor, event in pairs:
            result = db.execute("""
                DELETE FROM inference_events
                WHERE cursor_id = ?
                  AND event_id = ?
                  AND created < ?
            """, (cursor, event, cutoff))

            deleted += result.rowcount

        after = db.execute(
            "SELECT COUNT(*) FROM inference_events"
        ).fetchone()[0]

    print(json.dumps({
        "status": "ok",
        "confirmed": len(pairs),
        "deleted": deleted,
        "before": before,
        "after": after,
    }))


if __name__ == "__main__":
    main()
