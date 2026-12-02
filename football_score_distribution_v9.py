#!/usr/bin/env python3
"""Experimental coherent V3 score distribution.

No production integration.
No database writes.
"""

import math


def outcome(score):
    h, a = score
    return 0 if h > a else 1 if h == a else 2


def validate_probabilities(values):

    if (
        len(values) != 3
        or not all(
            math.isfinite(x) and 0 <= x <= 1
            for x in values
        )
        or abs(sum(values) - 1) > 1e-9
    ):
        raise ValueError("Invalid outcome probabilities")


def outcome_probabilities(grid):

    values = [0.0, 0.0, 0.0]

    for score, p in grid.items():
        values[outcome(score)] += p

    return tuple(values)


def reweight(grid, target):

    validate_probabilities(target)

    if not grid:
        raise ValueError("Empty score distribution")

    for score, p in grid.items():

        if (
            not isinstance(score, tuple)
            or len(score) != 2
            or not all(
                type(x) is int and 0 <= x <= 12
                for x in score
            )
            or not math.isfinite(p)
            or p < 0
        ):
            raise ValueError("Invalid score grid")

    if abs(sum(grid.values()) - 1) > 1e-9:
        raise ValueError("Invalid grid probability mass")

    base = outcome_probabilities(grid)

    if min(base) <= 0:
        raise ValueError("Empty outcome category")

    adjusted = {
        score: p * target[outcome(score)]
        / base[outcome(score)]
        for score, p in grid.items()
    }

    result = outcome_probabilities(adjusted)

    if max(
        abs(a - b)
        for a, b in zip(result, target)
    ) > 1e-10:
        raise ValueError("Outcome reconciliation failed")

    if abs(sum(adjusted.values()) - 1) > 1e-10:
        raise ValueError("Adjusted mass mismatch")

    return adjusted


def summarize(grid):

    if (
        not grid
        or any(
            not math.isfinite(p) or p < 0
            for p in grid.values()
        )
        or abs(sum(grid.values()) - 1) > 1e-9
    ):
        raise ValueError("Invalid distribution")

    expected_home = sum(
        h * p for (h, a), p in grid.items()
    )

    expected_away = sum(
        a * p for (h, a), p in grid.items()
    )

    score = max(grid, key=grid.get)

    return dict(
        probabilities=outcome_probabilities(grid),
        expected_home=expected_home,
        expected_away=expected_away,
        most_likely_score=score,
        score_probability=grid[score],
        over={
            line: sum(
                p for (h, a), p in grid.items()
                if h + a > line
            )
            for line in (0.5, 1.5, 2.5, 3.5, 4.5)
        },
        btts=sum(
            p for (h, a), p in grid.items()
            if h > 0 and a > 0
        ),
    )
