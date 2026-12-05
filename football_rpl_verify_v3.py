#!/usr/bin/env python3
"""Dynamic RPL matchcenter verification.

Default: read-only.
--write saves immutable verification evidence.
"""

import argparse
import hashlib
import json
from datetime import datetime, timezone

import football_rpl_adapter_v5 as adapter
import football_rpl_verify_v2 as verify
import football_rpl_compare_sources_v1 as compare
import football_rpl_matchcenter_audit_v1 as mc


FIRST_VERIFICATION_ROUND = 15


def require(condition, message):

    if not condition:
        raise RuntimeError(message)


def key(row):

    return (
        row["date"],
        row["home"],
        row["away"],
    )


def verify_results(snapshot):

    _, _, stored_path, stored_rows = (
        compare.latest_snapshot()
    )

    stored = {}

    for row in stored_rows:

        identity = key(row)

        require(
            identity not in stored,
            "Duplicate stored result",
        )

        stored[identity] = row

    now = datetime.now(timezone.utc)

    records = []

    for row in snapshot["results"]:

        if row["gw"] < FIRST_VERIFICATION_ROUND:
            continue

        identity = key(row)

        title = (
            f'GW{row["gw"]:02d} '
            f'{row["home"]} — {row["away"]}'
        )

        require(
            identity in stored,
            f"Missing stored result: {title}",
        )

        previous = stored[identity]

        expected_score = (
            f'{row["ft_home"]}:{row["ft_away"]}'
        )

        stored_score = (
            f'{previous["ft_home"]}:'
            f'{previous["ft_away"]}'
        )

        require(
            expected_score == stored_score,
            f"Stored score conflict: {title}",
        )

        require(
            int(previous["gw"]) == row["gw"],
            f"Stored round conflict: {title}",
        )

        kickoff = datetime.fromisoformat(
            row["kickoff_utc"]
        )

        require(
            kickoff.tzinfo is not None
            and kickoff < now,
            f"Invalid kickoff: {title}",
        )

        filename = (
            f'{row["date"]}_'
            f'{row["home"].replace(" ", "_")}_'
            f'{row["away"].replace(" ", "_")}'
            ".v2.json"
        )

        path = verify.VERIFIED / filename

        if path.exists():

            existing = json.loads(
                path.read_text(encoding="utf-8")
            )

            expected = {
                "schema": "bubus-rpl-verification-v2",
                "competition": "RPL",
                "season": snapshot["season"],
                "round": row["gw"],
                "date": row["date"],
                "home": row["home"],
                "away": row["away"],
                "score": expected_score,
                "matchcenter_url": row["matchcenter_url"],
                "status": "verified",
            }

            require(
                all(
                    existing.get(k) == v
                    for k, v in expected.items()
                ),
                f"Existing evidence conflict: {title}",
            )

            digest = existing.get(
                "matchcenter_sha256", ""
            )

            require(
                len(digest) == 64
                and all(c in "0123456789abcdef" for c in digest),
                "Invalid evidence hash",
            )

            checked = datetime.fromisoformat(
                existing["checked_utc"]
            )

            require(
                checked.tzinfo is not None
                and kickoff < checked <= now,
                "Invalid evidence timestamp",
            )

            records.append(existing)

            print("CACHED:", title, expected_score)

            continue

        raw = mc.fetch(row["matchcenter_url"])

        actual = verify.parse_matchcenter(
            raw,
            {
                "round": row["gw"],
                "date": row["date"],
                "time": kickoff.astimezone(
                    adapter.MSK
                ).strftime("%H:%M"),
                "home": row["home"],
                "away": row["away"],
            },
        )

        require(
            actual == expected_score,
            f"Matchcenter score conflict: {title}",
        )

        record = {
            "schema": "bubus-rpl-verification-v2",
            "competition": "RPL",
            "season": snapshot["season"],
            "round": row["gw"],
            "date": row["date"],
            "home": row["home"],
            "away": row["away"],
            "score": expected_score,
            "primary_source": adapter.primary.URL,
            "secondary_source": adapter.secondary.URL,
            "matchcenter_url": row["matchcenter_url"],
            "matchcenter_sha256": hashlib.sha256(
                raw
            ).hexdigest(),
            "primary_snapshot_sha256": stored_path.stem,
            "checked_utc": datetime.now(
                timezone.utc
            ).isoformat(),
            "status": "verified",
        }

        records.append(record)

        print("VERIFIED:", title, actual)

    return records


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--write",
        action="store_true",
    )

    args = parser.parse_args()

    snapshot = adapter.load()

    records = verify_results(snapshot)

    print("\n=== RPL VERIFICATION V3 ===")
    print("Verified results:", len(records))
    print("Pending fixtures (not accepted as results):", len(snapshot["pending"]))

    if args.write:

        verify.save_verified(records)

        print("EVIDENCE SAVED")

    else:

        print("READ ONLY — NO EVIDENCE WRITTEN")

    print("FORECAST JOURNAL UNCHANGED")
    print("NO TELEGRAM MESSAGES")


if __name__ == "__main__":
    main()
