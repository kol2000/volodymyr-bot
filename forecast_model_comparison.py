#!/usr/bin/env python3
"""Read-only comparison of football forecast model families."""

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from forecast_service import (
    JOURNAL,
    checksum,
    identity,
    fixture_identity,
    model_family,
    read_observation,
)


def outcome(score):
    return (
        0 if score[0] > score[1]
        else 2 if score[0] < score[1]
        else 1
    )


def confirmed_result(folder, record):

    path = folder / "results" / (
        identity(record) + ".json"
    )

    if not path.exists():
        return None

    result = json.loads(path.read_text())

    if result["forecast_sha256"] != checksum(record):
        raise ValueError("Result checksum mismatch: " + path.name)

    if result["match_id"] != record["match_id"]:
        raise ValueError("Result identity mismatch: " + path.name)

    if result["competition"] != record["competition"]:
        raise ValueError("Result competition mismatch: " + path.name)

    score = result["score_90"]

    if (
        not isinstance(score, list)
        or len(score) != 2
        or not all(type(x) is int and 0 <= x <= 30 for x in score)
        or result["actual"] != outcome(score)
    ):
        raise ValueError("Invalid result: " + path.name)

    return score


def metrics(rows):

    n = len(rows)

    correct = 0
    exact = 0
    goal_error = 0

    brier = []
    logloss = []

    for record, score in rows:

        actual = outcome(score)
        probs = record["probabilities"]

        pick = (
            max(range(3), key=lambda i: probs[i])
            if probs is not None
            else outcome(record["score"])
        )

        correct += pick == actual
        exact += record["score"] == score

        goal_error += sum(
            abs(a - b)
            for a, b in zip(record["score"], score)
        )

        if probs is not None:

            brier.append(sum(
                (probs[i] - (i == actual)) ** 2
                for i in range(3)
            ))

            logloss.append(
                -math.log(max(probs[actual], 1e-15))
            )

    return dict(
        settled=n,
        correct=correct,
        accuracy=correct / n if n else None,
        exact=exact,
        exact_rate=exact / n if n else None,
        goal_mae=goal_error / (2 * n) if n else None,
        probability_samples=len(brier),
        brier=sum(brier) / len(brier) if brier else None,
        logloss=(
            sum(logloss) / len(logloss)
            if logloss else None
        ),
    )


def compare_families(folder, fixtures, baseline, candidate):

    paired = defaultdict(list)
    probability_pairs = defaultdict(list)

    registered = 0
    settled = 0
    conflicts = 0

    for group in fixtures.values():

        if not {baseline, candidate}.issubset(group):
            continue

        registered += 1

        old = group[baseline]
        new = group[candidate]

        if old["competition"] != new["competition"]:
            raise ValueError("Paired competition mismatch")

        a = confirmed_result(folder, old)
        b = confirmed_result(folder, new)

        if a is None or b is None:
            continue

        if a != b:
            conflicts += 1
            continue

        settled += 1

        paired[baseline].append((old, a))
        paired[candidate].append((new, b))

        if (
            old["probabilities"] is not None
            and new["probabilities"] is not None
        ):
            probability_pairs[baseline].append((old, a))
            probability_pairs[candidate].append((new, b))

    return dict(
        registered_pairs=registered,
        settled_pairs=settled,
        pending_pairs=registered-settled-conflicts,
        conflicting_pairs=conflicts,
        paired_comparison={
            name: metrics(paired[name])
            for name in (baseline, candidate)
        },
        paired_probability_comparison={
            name: metrics(probability_pairs[name])
            for name in (baseline, candidate)
        },
    )


def compare(folder=JOURNAL):

    folder = Path(folder)

    fixtures = defaultdict(dict)
    models = defaultdict(list)
    model_totals = defaultdict(int)
    family_totals = defaultdict(int)
    family_results = defaultdict(list)

    for path in sorted(
        (folder / "observations").glob("*.json")
    ):

        row = read_observation(path)

        if path.stem != identity(row):
            raise ValueError("Observation identity mismatch")

        family = model_family(row)
        key = fixture_identity(row)

        if family in fixtures[key]:
            raise ValueError("Duplicate fixture/model")

        fixtures[key][family] = row

        score = confirmed_result(folder, row)

        model_totals[row["method"]] += 1
        family_totals[family] += 1

        if score is not None:
            models[row["method"]].append((row, score))
            family_results[family].append((row, score))

    families = sorted({
        family
        for group in fixtures.values()
        for family in group
    })

    comparisons = {}

    for family in sorted(set(families) | {"V8", "RPL-Ensemble50"}):

        if family == "legacy":
            continue

        comparisons["legacy_vs_" + family] = compare_families(
            folder, fixtures, "legacy", family
        )

    # Preserve the existing V8 report interface.
    result = dict(comparisons["legacy_vs_V8"])

    result.update(
        unique_fixtures=len(fixtures),
        registered_forecasts=sum(
            len(group) for group in fixtures.values()
        ),
        registered_by_family={
            family: sum(
                family in group
                for group in fixtures.values()
            )
            for family in families
        },
        individual_methods={
            name: dict(
                metrics(models[name]),
                registered=total,
                pending=total-len(models[name]),
            )
            for name, total in sorted(model_totals.items())
        },
        individual_families={
            name: dict(
                metrics(family_results[name]),
                registered=total,
                pending=total-len(family_results[name]),
            )
            for name, total in sorted(family_totals.items())
        },
        comparisons=comparisons,
    )

    return result


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--folder",
        type=Path,
        default=JOURNAL,
    )

    args = parser.parse_args()

    print(json.dumps(
        compare(args.folder),
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    ))
