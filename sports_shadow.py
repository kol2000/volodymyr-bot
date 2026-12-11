"""Read-only Sports.ru shadow observation."""

import json
import re
import sqlite3
import time
import urllib.request

from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from dataclasses import asdict

from live_football import Match, FootballError
from sports_source import parse_match
from sports_identity import (
    same_match,
    preserve_identity
)

ROOT = Path(__file__).resolve().parent
RESEARCH = ROOT / "state/source_research"
MOSCOW = ZoneInfo("Europe/Moscow")

ALLOWED = {
    "la-liga",
    "seria-a",
    "bundesliga",
    "ligue-1",
    "premier-league",
    "rfpl",
    "ucl",
    "uel",
    "uecl"
}


def fetch_match(url):
    if not re.fullmatch(
        r"https://www\.sports\.ru/football/match/"
        r"[a-zA-Z0-9_-]+/",
        url
    ):
        raise FootballError("sports_invalid_url")

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "BubusResearch/1.0",
            "Accept": "text/html"
        }
    )

    with urllib.request.urlopen(
        request, timeout=20
    ) as response:

        if response.geturl() != url:
            raise FootballError(
                "sports_unexpected_redirect"
            )

        raw = response.read(4_000_001)

        if len(raw) > 4_000_000:
            raise FootballError(
                "sports_response_too_large"
            )

    return raw.decode("utf-8")


def known_matches():
    db = sqlite3.connect(
        f"file:{ROOT / 'state/bot.sqlite3'}?mode=ro",
        uri=True
    )

    result = {}

    try:
        for key in (
            "livefootball:fnk_selection",
            "livefootball:soccer365_selection"
        ):
            row = db.execute(
                "SELECT value FROM settings WHERE key=?",
                (key,)
            ).fetchone()

            if not row:
                continue

            for item in json.loads(row[0]):
                try:
                    match = Match(**item)
                    result[match.id] = match
                except (TypeError, ValueError):
                    continue
    finally:
        db.close()

    return list(result.values())


def calendar_matches():
    data = json.loads(
        (RESEARCH / "sports_calendar.json").read_text()
    )

    result = []

    for item in data["itemListElement"]:
        row = item["item"]
        tournament = row["superEvent"]

        slug = tournament["url"].rstrip("/").split("/")[-1]

        if slug not in ALLOWED:
            continue

        kickoff = datetime.fromisoformat(
            row["startDate"]
        ).timestamp()

        result.append(Match(
            id=row["url"],
            competition=tournament["name"],
            home=row["homeTeam"]["name"],
            away=row["awayTeam"]["name"],
            kickoff=kickoff,
            status="scheduled",
            label="",
            home_score=None,
            away_score=None,
            url=row["url"],
            source="Sports.ru"
        ))

    return result


def observe():
    known = known_matches()
    calendar = calendar_matches()
    results = []

    for candidate in calendar:

        originals = [
            m for m in known
            if same_match(candidate, m)
        ]

        if len(originals) != 1:
            print("IDENTITY SKIP:", candidate.home,
                  candidate.away, len(originals))
            continue

        original = originals[0]

        print("\n" + "=" * 60)
        print("MATCH:", original.home, "-", original.away)
        print("ORIGINAL ID:", original.id)

        try:
            started = time.monotonic()

            html = fetch_match(candidate.url)

            incoming = parse_match(html)

            if not same_match(candidate, incoming):
                raise FootballError(
                    "sports_calendar_identity_mismatch"
                )

            mapped = preserve_identity(
                incoming, original
            )

            result = {
                "observed": time.time(),
                "sports_id": incoming.id,
                "original_id": original.id,
                "original_status": original.status,
                "original_score": [
                    original.home_score,
                    original.away_score
                ],
                "sports": asdict(mapped)
            }

            results.append(result)

            print("SPORTS ID:", incoming.id)
            print("PRESERVED ID:", mapped.id)
            print("STATUS:", mapped.status)
            print("SCORE:",
                  mapped.home_score, mapped.away_score)
            print("GOALS:", len(mapped.goals))

            for goal in mapped.goals:
                print(goal.minute, goal.player, goal.score)

            print("SECONDS:",
                  round(time.monotonic() - started, 3))

        except Exception as error:
            print("ERROR:", type(error).__name__, str(error))

        time.sleep(2)

    output = RESEARCH / "sports_shadow_latest.json"
    temporary = output.with_suffix(".tmp")

    temporary.write_text(json.dumps(
        results, ensure_ascii=False, indent=2
    ))

    temporary.replace(output)

    print("\nSUCCESS:", len(results), "/", len(calendar))
    print("REPORT:", output)
    print("DATABASE MODIFIED: NO")
    print("TELEGRAM MODIFIED: NO")


if __name__ == "__main__":
    observe()
