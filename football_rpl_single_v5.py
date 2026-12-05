#!/usr/bin/env python3
"""Strict RPL individual mathematical forecasting."""

import json
import math
import hashlib

from datetime import date, datetime, timezone

import football_rpl_adapter_v5 as adapter
import football_rpl_forecast_v5 as engine
import football_rpl_verify_v2 as verify
import football_rpl_compare_sources_v1 as compare

from soccer365_football import identity


import time
import threading
from copy import deepcopy

_CACHE_TTL = 300
_CACHE_LOCK = threading.Lock()
_CACHE_SNAPSHOT = None
_CACHE_TIME = 0.0


def current_snapshot():

    global _CACHE_SNAPSHOT, _CACHE_TIME

    with _CACHE_LOCK:

        now = time.monotonic()

        if (
            _CACHE_SNAPSHOT is not None
            and now - _CACHE_TIME < _CACHE_TTL
        ):
            return deepcopy(_CACHE_SNAPSHOT)

        snapshot = adapter.load()

        _CACHE_SNAPSHOT = deepcopy(snapshot)
        _CACHE_TIME = time.monotonic()

        return deepcopy(snapshot)


class RPLUnavailable(RuntimeError):
    pass


def require(condition, message):

    if not condition:
        raise RPLUnavailable(message)


def validate_evidence(snapshot, now):

    require(
        snapshot["schema"] == "bubus_rpl_adapter_v5",
        "Unexpected snapshot schema",
    )

    require(
        snapshot["season"] == adapter.SEASON,
        "Unexpected season",
    )

    require(
        not snapshot["pending"],
        "Unresolved RPL fixtures",
    )

    snapshots = {}

    verified = []

    for row in snapshot["results"]:

        if row["gw"] < 15:
            continue

        filename = (
            f'{row["date"]}_'
            f'{row["home"].replace(" ", "_")}_'
            f'{row["away"].replace(" ", "_")}'
            ".v2.json"
        )

        path = verify.VERIFIED / filename

        require(
            path.is_file(),
            f"Missing verification: {filename}",
        )

        evidence = json.loads(
            path.read_text(encoding="utf-8")
        )

        expected = dict(
            schema="bubus-rpl-verification-v2",
            competition="RPL",
            season=snapshot["season"],
            round=row["gw"],
            date=row["date"],
            home=row["home"],
            away=row["away"],
            score=f'{row["ft_home"]}:{row["ft_away"]}',
            primary_source=adapter.primary.URL,
            secondary_source=adapter.secondary.URL,
            matchcenter_url=row["matchcenter_url"],
            status="verified",
        )

        require(
            all(
                evidence.get(k) == v
                for k, v in expected.items()
            ),
            f"Verification conflict: {filename}",
        )

        for field in (
            "matchcenter_sha256",
            "primary_snapshot_sha256",
        ):

            digest = evidence.get(field, "")

            require(
                isinstance(digest, str)
                and len(digest) == 64
                and all(
                    c in "0123456789abcdef"
                    for c in digest
                ),
                f"Invalid evidence digest: {filename}",
            )

        checked = datetime.fromisoformat(
            evidence["checked_utc"]
        )

        kickoff = datetime.fromisoformat(
            row["kickoff_utc"]
        )

        require(
            checked.tzinfo is not None
            and kickoff < checked <= now,
            f"Invalid verification timestamp: {filename}",
        )

        digest = evidence["primary_snapshot_sha256"]

        if digest not in snapshots:

            source_path = compare.SNAPSHOTS / (
                digest + ".csv"
            )

            require(
                source_path.is_file(),
                "Missing referenced result snapshot",
            )

            require(
                hashlib.sha256(
                    source_path.read_bytes()
                ).hexdigest() == digest,
                "Referenced snapshot hash mismatch",
            )

            rows = engine.preview.read_csv(source_path)

            index = {}

            for item in rows:

                key = (
                    item["date"],
                    item["home"],
                    item["away"],
                )

                require(
                    key not in index,
                    "Duplicate stored result",
                )

                index[key] = item

            snapshots[digest] = index

        key = (
            row["date"],
            row["home"],
            row["away"],
        )

        original = snapshots[digest].get(key)

        require(
            original is not None,
            f"Result absent from evidence snapshot: {key}",
        )

        require(
            int(original["gw"]) == row["gw"]
            and int(original["ft_home"]) == row["ft_home"]
            and int(original["ft_away"]) == row["ft_away"],
            f"Evidence snapshot score conflict: {key}",
        )

        verified.append(filename)

    return verified


def canonical_team(name):

    aliases = {}

    for russian, english in adapter.primary.ALIASES.items():

        aliases[identity(russian)] = english
        aliases[identity(english)] = english

    aliases.update({
        identity("Динамо Москва"): "Dynamo Moscow",
        identity("Динамо Махачкала"): "Dynamo Makhachkala",
        identity("Родина Москва"): "Rodina Moscow",
        identity("Спартак Москва"): "Spartak Moscow",
        identity("ЦСКА Москва"): "CSKA Moscow",
        identity("Локомотив Москва"): "Lokomotiv Moscow",
    })

    result = aliases.get(identity(name))

    require(
        result is not None,
        f"Unknown RPL team: {name}",
    )

    return result


def training_snapshot(snapshot, now):
    """Use exactly the day boundary used by engine.calculate, without mutation.

    Today's results never enter the mathematical model. Their asynchronous
    verification must not block forecasts based on prior days. Old evidence
    remains mandatory; invalid/future dates are never silently discarded.
    """
    cutoff = now.astimezone(adapter.MSK).date()
    scoped = deepcopy(snapshot)
    rows = []
    for row in scoped["results"]:
        day = date.fromisoformat(row["date"])
        require(day <= cutoff, "Future historical result")
        if day < cutoff:
            rows.append(row)
    scoped["results"] = rows
    pending = []
    for row in scoped["pending"]:
        # Live or delayed-start games today are not missing training history. Keep old,
        # malformed, future and unknown-status entries fail-closed.
        if row.get("status") in (adapter.LIVE | adapter.SCHEDULED | {"awaiting_primary_result"}) and row.get("date") == cutoff.isoformat():
            try:
                kickoff = datetime.fromisoformat(row["kickoff_utc"])
                live_today = (kickoff.tzinfo is not None
                              and kickoff <= now
                              and kickoff.astimezone(adapter.MSK).date() == cutoff)
            except (KeyError, TypeError, ValueError):
                live_today = False
            if live_today:
                continue
        pending.append(row)
    scoped["pending"] = pending
    return scoped


def calculate_match(match, now=None, snapshot=None):

    now = now or datetime.now(timezone.utc)

    require(now.tzinfo is not None, "Timezone required")

    require(
        match.status == "scheduled",
        "Match is not scheduled",
    )

    require(
        type(match.kickoff) in (int, float)
        and math.isfinite(match.kickoff)
        and match.kickoff > now.timestamp(),
        "Invalid or past kickoff",
    )

    home = canonical_team(match.home)
    away = canonical_team(match.away)

    if snapshot is None:
        snapshot = current_snapshot()

    snapshot = training_snapshot(snapshot, now)
    evidence = validate_evidence(snapshot, now)

    selected = []

    for row in snapshot["upcoming"]:

        if row["home"] != home or row["away"] != away:
            continue

        kickoff = datetime.fromisoformat(
            row["kickoff_utc"]
        )

        if abs(
            kickoff.timestamp() - match.kickoff
        ) > 1:
            continue

        selected.append(row)

    require(
        len(selected) == 1,
        "Cannot uniquely confirm RPL fixture",
    )

    scoped = dict(snapshot)
    scoped["upcoming"] = selected

    games = engine.load_history(snapshot, now)

    forecasts = engine.calculate(
        scoped, games, now
    )

    require(
        len(forecasts) == 1,
        "Unexpected forecast count",
    )

    forecast = forecasts[0]

    require(
        forecast["research_engine"]
        == "RPL-Ensemble50+coherent-score-v9",
        "Unexpected mathematical engine",
    )

    p = forecast["probabilities"]

    require(
        len(p) == 3
        and all(
            math.isfinite(x) and 0 <= x <= 1
            for x in p
        )
        and abs(sum(p) - 1) < 1e-8,
        "Invalid probabilities",
    )

    require(
        forecast["production_eligible"] is False,
        "Unexpected eligibility",
    )

    return dict(
        schema="bubus_rpl_single_v5",
        model="RPL-Ensemble50",
        league="RPL",
        competition=match.competition,
        match_id=str(match.id),
        home=match.home,
        away=match.away,
        kickoff=match.kickoff,
        created_utc=now.isoformat(),
        snapshot_id=snapshot["snapshot_id"],
        training_before=forecast["training_before"],
        history_count=forecast["history_count"],
        probabilities=dict(
            home=p[0],
            draw=p[1],
            away=p[2],
        ),
        expected_goals=forecast["expected_goals"],
        score=list(forecast["score"]),
        score_probability=forecast["score_probability"],
        over={
            str(k): v
            for k, v in forecast["over"].items()
        },
        btts=forecast["btts"],
        verified_results=len(evidence),
        candidate_probabilities=forecast[
            "candidate_probabilities"
        ],
        production_eligible=False,
    )
