#!/usr/bin/env python3
"""Experimental chronological probability calibration.

No production integration.
No database writes.
"""

import math

MIN_SAMPLES = 40
PRIOR_STRENGTH = 100.0


def validate(p):

    if (
        len(p) != 3
        or not all(
            math.isfinite(x) and 0 <= x <= 1
            for x in p
        )
        or abs(sum(p) - 1) > 1e-8
    ):
        raise ValueError("Invalid probabilities")


def calibrate(probabilities, history, window=120):

    validate(probabilities)

    if type(window) is not int or window <= 0:
        raise ValueError("Invalid calibration window")

    recent = list(history)[-window:]

    n = len(recent)

    if n < MIN_SAMPLES:
        return tuple(probabilities)

    predicted = [0.0, 0.0, 0.0]
    observed = [0.0, 0.0, 0.0]

    for p, actual in recent:

        validate(p)

        if type(actual) is not int or actual not in (0, 1, 2):
            raise ValueError("Invalid historical outcome")

        for i in range(3):
            predicted[i] += p[i]
            observed[i] += int(actual == i)

    # Regularization towards no correction.
    # Small samples must not produce extreme adjustments.

    factors = [
        (
            observed[i] + PRIOR_STRENGTH / 3
        ) / (
            predicted[i] + PRIOR_STRENGTH / 3
        )
        for i in range(3)
    ]

    factors = [
        max(0.75, min(1.25, f))
        for f in factors
    ]

    adjusted = [
        probabilities[i] * factors[i]
        for i in range(3)
    ]

    total = sum(adjusted)

    result = tuple(
        x / total for x in adjusted
    )

    validate(result)

    return result
