#!/usr/bin/env python3
"""Read-only paired score distribution backtest."""

import math
from datetime import date, datetime
from zoneinfo import ZoneInfo
from collections import defaultdict
from contextlib import redirect_stdout
import io

import football_forecast_live_v7 as engine
import football_forecast_data_live_v1 as loader
import football_forecast_research_v8_1 as research
import football_totals_research_v1 as totals

from football_score_distribution_v9 import (
    reweight,
    summarize,
    outcome_probabilities,
)

LEAGUES = (
    "EPL",
    "LaLiga",
    "SerieA",
    "Bundesliga",
    "Ligue1",
)

START = date(2026, 7, 1)
END = datetime.now(ZoneInfo("Europe/Moscow")).date()


def metrics(rows):

    n = len(rows)

    if not n:
        return {}

    return dict(
        matches=n,
        exact=sum(r["exact"] for r in rows) / n,
        goal_mae=sum(r["mae"] for r in rows) / n,
        expected_goal_mae=sum(
            r["expected_mae"] for r in rows
        ) / n,
        score_logloss=sum(r["loss"] for r in rows) / n,
        over25_brier=sum(r["over25"] for r in rows) / n,
        btts_brier=sum(r["btts"] for r in rows) / n,
    )


def evaluate(grid, actual):

    result = summarize(grid)

    h, a = actual

    predicted = result["most_likely_score"]

    return dict(
        exact=int(predicted == actual),
        mae=(
            abs(predicted[0] - h)
            + abs(predicted[1] - a)
        ) / 2,
        expected_mae=(
            abs(result["expected_home"] - h)
            + abs(result["expected_away"] - a)
        ) / 2,
        loss=-math.log(
            max(grid.get(actual, 0), 1e-15)
        ),
        over25=(
            result["over"][2.5] - int(h + a > 2.5)
        ) ** 2,
        btts=(
            result["btts"] - int(h > 0 and a > 0)
        ) ** 2,
    )


all_rows = defaultdict(list)

for league in LEAGUES:

    print("\n" + "=" * 65)
    print("LEAGUE:", league)

    with redirect_stdout(io.StringIO()):

        season = loader.load_current_matches(
            leagues=(league,)
        )

        context = research.build_context(
            as_of=END,
            season_data=(
                season["matches"],
                season["counts"],
            ),
            leagues=(league,),
        )

    matches = sorted(
        context["combined"],
        key=lambda m: (m.day, m.home, m.away),
    )

    rows = defaultdict(list)
    cache = {}
    skipped = 0

    for match in matches:

        if not START <= match.day < END:
            continue

        day = match.day

        if day not in cache:

            past = [
                m for m in matches if m.day < day
            ]

            ratings = engine.rating_before(past, day)

            cache[day] = (past, ratings)

        past, ratings = cache[day]

        assert all(m.day < day for m in past)

        fixture = dict(
            league=league,
            day=day,
            home_id=match.home,
            away_id=match.away,
        )

        forecasts, reason = engine.forecast_at(
            fixture, past, ratings
        )

        if forecasts is None:
            skipped += 1
            continue

        distribution = totals.score_distribution(
            match.home,
            match.away,
            past,
            league,
            day,
        )

        if distribution is None:
            skipped += 1
            continue

        _, _, original = distribution

        actual = tuple(match.goals)

        if max(actual) > 12:
            skipped += 1
            continue

        p2 = outcome_probabilities(original)

        assert max(
            abs(a-b)
            for a,b in zip(p2, forecasts["V2"])
        ) < 1e-10

        adjusted = reweight(
            original, forecasts["V3"]
        )

        for name, grid in (
            ("V8_SCORE", original),
            ("V9_SCORE", adjusted),
        ):

            result = evaluate(grid, actual)

            rows[name].append(result)
            all_rows[name].append(result)

    print("Skipped:", skipped)

    for name in ("V8_SCORE", "V9_SCORE"):
        print(name, metrics(rows[name]))

print("\n" + "=" * 65)
print("ALL FIVE LEAGUES")

for name in ("V8_SCORE", "V9_SCORE"):
    print(name, metrics(all_rows[name]))

print("\nOUTCOME PROBABILITIES V3 PRESERVED")
print("NO DATABASE WRITES")
print("NO PRODUCTION CHANGES")
print("NO TELEGRAM MESSAGES")
