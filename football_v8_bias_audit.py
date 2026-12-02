#!/usr/bin/env python3
"""Read-only chronological V2/V3 probability audit."""

import math
from collections import defaultdict, Counter
from datetime import date, datetime
from zoneinfo import ZoneInfo
from contextlib import redirect_stdout
import io

import football_forecast_live_v7 as engine
import football_forecast_data_live_v1 as loader
import football_forecast_research_v8_1 as research


LEAGUES = (
    "EPL",
    "LaLiga",
    "SerieA",
    "Bundesliga",
    "Ligue1",
)

START = date(2026, 7, 1)
END = datetime.now(ZoneInfo("Europe/Moscow")).date()


def outcome(score):
    return (
        0 if score[0] > score[1]
        else 2 if score[0] < score[1]
        else 1
    )


def summarize(rows):

    n = len(rows)

    if not n:
        print("NO DATA")
        return

    actual_counts = Counter()
    picks = Counter()

    mean_probs = [0.0, 0.0, 0.0]

    correct = 0
    brier = 0
    logloss = 0

    for p, actual in rows:

        assert len(p) == 3
        assert all(
            math.isfinite(x) and 0 <= x <= 1
            for x in p
        )
        assert abs(sum(p) - 1) < 1e-6

        actual_counts[actual] += 1

        pick = max(range(3), key=lambda i: p[i])

        picks[pick] += 1
        correct += pick == actual

        for i in range(3):
            mean_probs[i] += p[i]

        brier += sum(
            (p[i] - (i == actual)) ** 2
            for i in range(3)
        )

        logloss -= math.log(
            max(p[actual], 1e-15)
        )

    print("Matches:", n)
    print("Accuracy:", f"{correct / n:.2%}")
    print("Brier:", round(brier / n, 6))
    print("LogLoss:", round(logloss / n, 6))

    for i, label in enumerate(("HOME", "DRAW", "AWAY")):

        predicted = mean_probs[i] / n
        actual = actual_counts[i] / n
        selected = picks[i] / n

        print(
            f"{label:5s}",
            "| Mean probability:", f"{predicted:.2%}",
            "| Actual:", f"{actual:.2%}",
            "| Bias:", f"{predicted-actual:+.2%}",
            "| Top pick:", f"{selected:.2%}",
        )


all_rows = defaultdict(list)

for league in LEAGUES:

    print("\n" + "=" * 70)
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

    targets = [
        m for m in matches
        if START <= m.day < END
    ]

    rows = defaultdict(list)
    cache = {}

    skipped = 0

    for match in targets:

        day = match.day

        if day not in cache:

            past = [
                m for m in matches
                if m.day < day
            ]

            ratings = engine.rating_before(
                past, day
            )

            cache[day] = (past, ratings)

        past, ratings = cache[day]

        assert all(
            m.day < day for m in past
        )

        fixture = dict(
            league=league,
            day=day,
            home_id=match.home,
            away_id=match.away,
        )

        forecasts, reason = engine.forecast_at(
            fixture,
            past,
            ratings,
        )

        if forecasts is None:
            skipped += 1
            continue

        actual = outcome(match.goals)

        for model in ("V1", "V2", "V3"):

            item = (forecasts[model], actual)

            rows[model].append(item)
            all_rows[model].append(item)

    print("Historical matches:", len(matches))
    print("Target matches:", len(targets))
    print("Skipped:", skipped)

    for model in ("V1", "V2", "V3"):

        print("\nMODEL:", model)
        summarize(rows[model])

print("\n" + "=" * 70)
print("ALL FIVE LEAGUES")

for model in ("V1", "V2", "V3"):

    print("\nMODEL:", model)
    summarize(all_rows[model])

print("\nAUDIT COMPLETED")
print("NO DATABASE WRITES")
print("NO FORECAST MODIFICATIONS")
print("NO TELEGRAM MESSAGES")
