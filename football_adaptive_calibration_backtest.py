#!/usr/bin/env python3
"""Chronological experimental calibration backtest."""

import math
import io

from datetime import date, datetime
from zoneinfo import ZoneInfo
from collections import defaultdict
from contextlib import redirect_stdout

import football_forecast_live_v7 as engine
import football_forecast_data_live_v1 as loader
import football_forecast_research_v8_1 as research

from football_adaptive_calibration_v1 import calibrate


LEAGUES = (
    "EPL",
    "LaLiga",
    "SerieA",
    "Bundesliga",
    "Ligue1",
)

WINDOWS = (60, 120, 240, 480)

WARMUP = date(2025, 7, 1)
START = date(2026, 7, 1)
END = datetime.now(ZoneInfo("Europe/Moscow")).date()

VARIANTS = (
    "BASE",
    "CAL60",
    "CAL120",
    "CAL240",
    "CAL480",
)


def outcome(score):

    h, a = score

    return 0 if h > a else 1 if h == a else 2


def metrics(rows):

    n = len(rows)

    if not n:
        return {}

    correct = 0
    brier = 0
    logloss = 0

    mean = [0.0] * 3
    actual_mean = [0.0] * 3

    for p, y in rows:

        correct += max(
            range(3),
            key=lambda i: p[i]
        ) == y

        brier += sum(
            (p[i] - int(i == y)) ** 2
            for i in range(3)
        )

        logloss -= math.log(
            max(p[y], 1e-15)
        )

        for i in range(3):
            mean[i] += p[i]
            actual_mean[i] += int(i == y)

    return dict(
        matches=n,
        accuracy=round(correct / n, 6),
        brier=round(brier / n, 6),
        logloss=round(logloss / n, 6),
        bias=[
            round(
                (mean[i] - actual_mean[i]) / n,
                6
            )
            for i in range(3)
        ],
    )


overall = defaultdict(list)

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

    days = defaultdict(list)

    for match in matches:

        if WARMUP <= match.day < END:
            days[match.day].append(match)

    history = []
    rows = defaultdict(list)

    skipped = 0

    for day in sorted(days):

        past = [
            m for m in matches
            if m.day < day
        ]

        assert all(m.day < day for m in past)

        ratings = engine.rating_before(
            past, day
        )

        daily = []

        for match in days[day]:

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

                if day >= START:
                    skipped += 1

                continue

            base = forecasts["V3"]
            actual = outcome(match.goals)

            if day >= START:

                values = {"BASE": base}

                for window in WINDOWS:

                    values[f"CAL{window}"] = calibrate(
                        base,
                        history,
                        window,
                    )

                for name, probabilities in values.items():

                    item = (probabilities, actual)

                    rows[name].append(item)
                    overall[name].append(item)

            daily.append((base, actual))

        # Prevent same-day leakage.
        history.extend(daily)

    print("Calibration history:", len(history))
    print("Skipped test matches:", skipped)

    for name in VARIANTS:
        print(name, metrics(rows[name]))

print("\n" + "=" * 70)
print("ALL FIVE LEAGUES")

for name in VARIANTS:
    print(name, metrics(overall[name]))

print("\nCHRONOLOGICAL CALIBRATION COMPLETED")
print("NO SAME-DAY RESULT LEAKAGE")
print("NO DATABASE WRITES")
print("NO PRODUCTION CHANGES")
print("NO TELEGRAM MESSAGES")
