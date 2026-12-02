#!/usr/bin/env python3
"""UCL verified result pipeline."""

import argparse
import subprocess
import sys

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


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--write",
        action="store_true",
    )

    args = parser.parse_args()

    if args.write:

        subprocess.run(
            [
                sys.executable, "-u", "-B",
                str(ROOT / "football_uefa_fetch_v24.py"),
                "--fetch", "--attempts", "2",
            ],
            cwd=ROOT,
            check=True,
            timeout=180,
        )

        run("--observe")
        run("--commit")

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
