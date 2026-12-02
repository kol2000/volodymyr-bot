#!/usr/bin/env python3
"""Read-only RPL ensemble research."""

import csv
import math
from collections import defaultdict
from pathlib import Path

SOURCE = Path(
    "state/football_expansion/mega_v11/"
    "reports_v12/predictions.csv"
)

WEIGHTS = (0, .25, .50, .75, 1.0)

OUTCOMES = {"H": 0, "D": 1, "A": 2}

matches = defaultdict(dict)

with SOURCE.open() as f:

    for row in csv.DictReader(f):

        if row["tournament"] != "RPL":
            continue

        key = (
            row["season"],
            row["date"],
            row["home"],
            row["away"],
        )

        model = row["model"]

        if model in matches[key]:
            raise RuntimeError("Duplicate model")

        p = tuple(
            float(row[field])
            for field in (
                "p_home",
                "p_draw",
                "p_away",
            )
        )

        if (
            not all(math.isfinite(x) and 0 <= x <= 1 for x in p)
            or abs(sum(p) - 1) > 1e-6
        ):
            raise ValueError("Invalid probabilities")

        matches[key][model] = (
            p, OUTCOMES[row["actual"]]
        )


def metrics(rows):

    n = len(rows)

    if not n:
        return None

    correct = sum(
        max(range(3), key=lambda i: p[i]) == y
        for p, y in rows
    )

    brier = sum(
        sum(
            (p[i] - int(i == y)) ** 2
            for i in range(3)
        )
        for p, y in rows
    ) / n

    logloss = -sum(
        math.log(max(p[y], 1e-15))
        for p, y in rows
    ) / n

    return correct / n, brier, logloss


for season in ("2024/25", "2025/26", "2026/27", "ALL"):

    print("\n" + "=" * 70)
    print("SEASON:", season)

    sample = []

    for key, group in matches.items():

        if season != "ALL" and key[0] != season:
            continue

        if not {"Elo", "V3"}.issubset(group):
            continue

        elo, actual = group["Elo"]
        v3, actual_v3 = group["V3"]

        if actual != actual_v3:
            raise RuntimeError("Outcome conflict")

        sample.append((elo, v3, actual))

    print("Matched fixtures:", len(sample))

    for weight in WEIGHTS:

        rows = []

        for elo, v3, actual in sample:

            p = tuple(
                weight * elo[i]
                + (1 - weight) * v3[i]
                for i in range(3)
            )

            rows.append((p, actual))

        result = metrics(rows)

        if result is None:
            continue

        accuracy, brier, logloss = result

        print(
            f"Elo={weight:6.0%}",
            f"V3={1-weight:6.0%}",
            f"Accuracy={accuracy:.2%}",
            f"Brier={brier:.6f}",
            f"LogLoss={logloss:.6f}",
        )

print("\nRESEARCH ONLY")
print("NO PRODUCTION CHANGES")
