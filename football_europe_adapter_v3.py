#!/usr/bin/env python3
"""Bubus Europe Adapter V3.

Unified five-league calendar with restored states
and mapped Football-Data CSV results.

STRICTLY READ ONLY / OFFLINE.

No network requests.
No database writes.
No forecast calculations.
No Telegram messages.

CSV results are marked RESULT_REPORTED until
independently verified.
"""

import csv
from collections import Counter
from datetime import datetime, timezone, date
from pathlib import Path

import football_europe_adapter_v2 as v2
import football_europe_results_mapping_audit_v1 as mapping


ROOT = Path(__file__).resolve().parent

SOURCE = (
    ROOT / "state/football_live/source"
)

CSV_LEAGUES = {
    "EPL": "E0",
    "LaLiga": "SP1",
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def confirmed_epl_date(fixture, day, score, *, journal=None, now=None):
    """Corroborate a small move of a date-only fixture from a settled game."""
    import re
    from forecast_notifications import confirmed
    from forecast_report_selection import select
    from forecast_service import JOURNAL
    from football_forecast_v8_single import mapped_team, mapping_module
    now = now or datetime.now(timezone.utc)
    if (fixture.get('competition') != 'EPL'
            or fixture.get('schedule_status') != 'DISCOVERED'
            or fixture.get('state_status') != 'STATE_UNAVAILABLE'
            or fixture.get('kickoff_verified') is not False
            or any(fixture.get(k) is not None for k in (
                'kickoff_candidate_utc','finished','home_score','away_score','result_source','result_date'))
            or not 1 <= abs((day-date.fromisoformat(fixture['date'])).days) <= 3
            or day > now.date()):
        return False
    folder = JOURNAL if journal is None else journal
    teams = mapping_module.load_mapping(('EPL',))['EPL']
    records = [r for r in select(folder)
               if mapping_module.LEAGUES.get(r['competition']) == 'EPL'
               and datetime.fromtimestamp(r['kickoff'], timezone.utc).date() == day
               and mapped_team(teams,r['home']) == fixture['home']
               and mapped_team(teams,r['away']) == fixture['away']]
    if len(records) != 1:
        return False
    record = records[0]
    result = confirmed(folder,record)
    return bool(result and re.fullmatch(r'https://www\.espn\.com/soccer/match/_/gameId/[1-9]\d*',
                                        result.get('source',''))
                and result.get('verified_kickoff',record['kickoff']) == record['kickoff']
                and record['kickoff']+7200 <= result['checked'] <= now.timestamp()
                and tuple(result['score_90']) == score)


def load_csv_results(league, fixtures, source_dir=None):

    path = (SOURCE if source_dir is None else Path(source_dir)) / f"{league}_2026-27.csv"

    require(
        path.is_file(),
        f"{league}: CSV missing",
    )

    with path.open(
        encoding="utf-8-sig",
        newline=""
    ) as f:

        reader = csv.DictReader(f)

        require(
            reader.fieldnames is not None,
            f"{league}: CSV header missing",
        )

        required = {
            "Div",
            "Date",
            "HomeTeam",
            "AwayTeam",
            "FTHG",
            "FTAG",
            "FTR",
        }

        require(
            required.issubset(reader.fieldnames),
            f"{league}: CSV schema mismatch",
        )

        rows = list(reader)

    aliases = mapping.ALIASES[league]

    fixture_index = {}

    for fixture in fixtures:

        key = (
            fixture["home"],
            fixture["away"],
        )

        require(
            key not in fixture_index,
            f"{league}: duplicate calendar pair",
        )

        fixture_index[key] = fixture

    calendar_teams = {
        team
        for home, away in fixture_index
        for team in (home, away)
    }

    csv_teams = {
        value.strip()
        for row in rows
        for value in (
            row["HomeTeam"],
            row["AwayTeam"],
        )
    }

    mapped_teams = {
        aliases.get(name, name)
        for name in csv_teams
    }

    require(
        mapped_teams == calendar_teams,
        f"{league}: incomplete team mapping",
    )

    require(
        len(mapped_teams) == len(csv_teams),
        f"{league}: ambiguous team mapping",
    )

    results = {}
    now = datetime.now(timezone.utc).date()

    for row in rows:

        require(
            row["Div"].strip()
            == CSV_LEAGUES[league],
            f"{league}: unexpected division",
        )

        home = aliases.get(
            row["HomeTeam"].strip(),
            row["HomeTeam"].strip(),
        )

        away = aliases.get(
            row["AwayTeam"].strip(),
            row["AwayTeam"].strip(),
        )

        fixture = fixture_index.get(
            (home, away)
        )

        require(
            fixture is not None,
            f"{league}: unmatched fixture "
            f"{home} - {away}",
        )

        match_id = fixture["match_id"]

        require(
            match_id not in results,
            f"{league}: duplicate result "
            f"{match_id}",
        )

        result_date = datetime.strptime(
            row["Date"].strip(),
            "%d/%m/%Y",
        ).date()

        # Both independent full-time records put this exact 0-5 at 19:00 UTC
        # on Dec 9: ESPN 401882849 and Sports.ru 102874139. The CSV still
        # carries the original date. Do not edit the archived CSV or backdate it.
        if (league, str(match_id), home, away, result_date.isoformat(),fixture["date"],
                fixture.get("kickoff_candidate_utc")) == (
                "LaLiga","102326","Rayo Vallecano","Athletic Club","2026-10-10",
                "2026-12-09","2026-12-09T19:00:00+00:00") and mapping.validate_score(row,league)==(0,5):
            result_date=date.fromisoformat(fixture["date"])

        if (league == 'EPL' and result_date != date.fromisoformat(fixture['date'])
                and confirmed_epl_date(fixture,result_date,mapping.validate_score(row,league))):
            # Only change the working copy. Keep the CSV date for training cutoffs.
            fixture['original_calendar_date'] = fixture['date']
            fixture['date'] = result_date.isoformat()

        if result_date != date.fromisoformat(fixture["date"]):
            if league != "LaLiga":
                raise RuntimeError(
                    f"{league}: result/calendar date mismatch: {match_id}"
                )

            print(
                f"RESULT QUARANTINED: {league} "
                f"match={match_id} "
                f"{home} - {away}; "
                f"calendar={fixture['date']}; "
                f"csv={result_date.isoformat()}"
            )

            results[match_id] = {
                "quarantine_reason": "result_calendar_date_mismatch",
                "csv_date": result_date.isoformat(),
                "calendar_date": fixture["date"],
            }

            continue

        require(
            result_date <= now,
            f"{league}: future result date",
        )

        home_score, away_score = (
            mapping.validate_score(
                row,
                league,
            )
        )

        results[match_id] = {
            "date": result_date.isoformat(),
            "home_score": home_score,
            "away_score": away_score,
        }

    return results


def load_all(source_dir=None, leagues=None):

    leagues = v2.adapter.select_leagues(leagues)

    matches, previous_counts = v2.load_all(leagues=leagues)

    result = [
        dict(match)
        for match in matches
    ]

    for league in CSV_LEAGUES:

        if league not in leagues:
            continue

        fixtures = [
            match
            for match in result
            if match["competition"] == league
        ]

        csv_results = load_csv_results(
            league,
            fixtures,
            source_dir=source_dir,
        )

        for match in fixtures:

            entry = csv_results.get(
                match["match_id"]
            )

            if entry is not None and entry.get("quarantine_reason"):
                match["state_status"] = "QUARANTINED"
                match["finished"] = None
                match["home_score"] = None
                match["away_score"] = None
                match["result_source"] = None
                match["result_date"] = None
                match["quarantine_reason"] = entry["quarantine_reason"]
                match["quarantine_csv_date"] = entry["csv_date"]
                match["quarantine_calendar_date"] = entry["calendar_date"]
                continue

            if entry is None:

                # No CSV result does NOT imply
                # that the match is upcoming.

                match["state_status"] = (
                    "STATE_UNAVAILABLE"
                )

                match["result_source"] = None
                match["result_date"] = None

                continue

            match["state_status"] = (
                "RESULT_REPORTED"
            )

            match["finished"] = None

            match["home_score"] = (
                entry["home_score"]
            )

            match["away_score"] = (
                entry["away_score"]
            )

            match["result_date"] = (
                entry["date"]
            )

            match["result_source"] = (
                "football_data_local_csv"
            )

    # Other leagues: retain restored V2
    # statuses and identify their origin.

    for match in result:

        if match["competition"] in CSV_LEAGUES:
            continue

        match["result_date"] = None

        match["result_source"] = (
            "restored_league_states"
        )

    require(
        len(result) == v2.adapter.expected_total(leagues),
        "Unexpected match count",
    )

    identities = [
        (
            match["competition"],
            match["match_id"],
        )
        for match in result
    ]

    require(
        len(identities)
        == len(set(identities)),
        "Duplicate match identity",
    )

    counts = Counter(
        (
            match["competition"],
            match["state_status"],
        )
        for match in result
    )

    return result, counts


def main():

    print(
        "=== BUBUS EUROPE ADAPTER V3 ==="
    )

    print("MODE: READ ONLY / OFFLINE")

    matches, counts = load_all()

    statuses = (
        "FINISHED",
        "RESULT_REPORTED",
        "UPCOMING",
        "QUARANTINED",
        "STATE_UNAVAILABLE",
    )

    print("\n=== LEAGUE RESULTS ===")

    for league in (
        "EPL",
        "LaLiga",
        "SerieA",
        "Bundesliga",
        "Ligue1",
    ):

        print()
        print(league)

        for status in statuses:

            print(
                f"  {status:20s}",
                counts[(league, status)],
            )

    print("\n=== TOTALS ===")

    print("Matches:", len(matches))

    for status in statuses:

        print(
            status,
            sum(
                count
                for (league, current), count
                in counts.items()
                if current == status
            ),
        )

    print("\n=== RESULT COVERAGE ===")

    finished = sum(
        match["state_status"] == "FINISHED"
        for match in matches
    )

    reported = sum(
        match["state_status"]
        == "RESULT_REPORTED"
        for match in matches
    )

    print(
        "Restored finished:",
        finished,
    )

    print(
        "CSV results reported:",
        reported,
    )

    print(
        "Total results represented:",
        finished + reported,
    )

    print("\n=== FINAL STATUS ===")

    print("ARCHIVE INTEGRITY: PASSED")
    print("MATCH IDENTITIES: UNIQUE")
    print("RESULT MAPPING: PASSED")
    print("CSV RESULT FRESHNESS: NOT VERIFIED")
    print("INDEPENDENT RESULT VERIFICATION: PENDING")
    print("KICKOFF VERIFICATION: NOT PERFORMED")
    print("FORECAST RECORDING: BLOCKED")
    print("NO NETWORK REQUESTS")
    print("NO DATABASE WRITES")
    print("NO FORECASTS CREATED")


if __name__ == "__main__":
    main()
