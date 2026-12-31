#!/usr/bin/env python3
"""UCL verified result pipeline."""

import argparse
import subprocess
import sys
import sqlite3
from datetime import datetime, timedelta, timezone

from pathlib import Path


ROOT = Path(__file__).resolve().parent

OBSERVATIONS = (
    "state/football_forward/"
    "uefa_observations_v30.json"
)

LEGACY = "/dev/null/nonexistent"


def run(mode=None):

    command = [
        sys.executable,
        "-u",
        "-B",
        str(ROOT / "football_ucl_results_v26.py"),
        "--observations",
        OBSERVATIONS,
        "--legacy",
        LEGACY,
    ]

    if mode:
        command.append(mode)

    result = subprocess.run(
        command,
        cwd=ROOT,
        check=True,
        timeout=180,
    )

    return result.returncode


def due(db, now):
    with sqlite3.connect(Path(db).resolve().as_uri()+'?mode=ro', uri=True) as conn:
        rows = conn.execute("""SELECT f.kickoff_utc, r.fixture_id
            FROM fixtures f LEFT JOIN results r ON r.fixture_id=f.id
            WHERE f.competition='UCL'""").fetchall()
    if not rows:
        raise ValueError('Empty UCL fixture registry')
    return any(done is None and datetime.fromisoformat(kickoff.replace('Z','+00:00'))
               + timedelta(hours=12) <= now for kickoff, done in rows)


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--write",
        action="store_true",
    )

    args = parser.parse_args()

    if args.write and due(ROOT/'state/football_forward/forward_v14.sqlite3', datetime.now(timezone.utc)):
        subprocess.run(
            [
                sys.executable, "-u", "-B",
                str(ROOT / "football_uefa_fetch_v24.py"),
                "--fetch", "--require-uefa", "--attempts", "2",
            ],
            cwd=ROOT,
            check=True,
            timeout=180,
        )

        run("--observe")
        run("--commit")

    elif args.write:
        print("UCL: no results due for verification; local settlement only")

    if args.write:
        subprocess.run(
            [
                sys.executable, "-B",
                str(ROOT / "football_ucl_settlement_v33.py"),
                "--write",
            ],
            cwd=ROOT,
            check=True,
            timeout=120,
        )

        print("UCL RESULT PIPELINE: COMPLETE")

    else:

        run()

        print("UCL RESULT PIPELINE: READ ONLY")


if __name__ == "__main__":
    main()
