#!/usr/bin/env python3
"""Strict single-match UCL mathematical forecast."""

import json
import math
import re

from datetime import datetime, timezone

import football_ucl_adapter_v31 as adapter
import football_ucl_score_v30 as engine
import football_ucl_soccer365_mapping_v31 as mapping
import football_mega_backtest_v12 as m
import football_forward_ucl_v15 as v15


MODEL = "UCL-Poisson12-or-Elo"


class UCLUnavailable(RuntimeError):
    pass


def require(condition, message):

    if not condition:
        raise UCLUnavailable(message)


def calculate_match(match, now=None):

    now = now or datetime.now(timezone.utc)

    require(now.tzinfo is not None, "Timezone required")

    require(
        match.competition in mapping.COMPETITIONS,
        "Unsupported UCL competition",
    )

    require(
        re.fullmatch(r"s365:\d+", str(match.id)) is not None,
        "Invalid Soccer365 match ID",
    )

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

    mapping.validate_mapping(
        json.loads(v15.MAPPING.read_text())
    )

    home = mapping.canonical_team(match.home)
    away = mapping.canonical_team(match.away)

    kickoff = datetime.fromtimestamp(
        match.kickoff, timezone.utc
    )

    # Identify the official round without guessing.
    calendar, digest = adapter.v23.certified_calendar(
        adapter.HTML,
        v15.SNAPSHOT / "UCL_fixtures_2627.csv",
        6,
    )

    rounds = [
        number
        for number in (6, 7, 8)
        for official, h, a in calendar[number]
        if h == home
        and a == away
        and abs(
            (official - kickoff).total_seconds()
        ) <= 1
    ]

    require(
        len(rounds) == 1,
        "Cannot uniquely identify official fixture",
    )

    snapshot = adapter.load(
        round_no=rounds[0],
        now=now,
    )

    matches = [
        row for row in snapshot["fixtures"]
        if row["raw_home"] == home
        and row["raw_away"] == away
        and abs(
            (
                datetime.fromisoformat(
                    row["kickoff_utc"]
                ) - kickoff
            ).total_seconds()
        ) <= 1
    ]

    require(
        len(matches) == 1,
        "Fixture not certified",
    )

    row = matches[0]

    cutoff = min(now.date(), kickoff.date())

    past = [
        game for game in snapshot["history"]
        if game.day < cutoff
    ]

    candidate = m.Match(
        kickoff.date(),
        "UCL",
        row["home"],
        row["away"],
        0,
        0,
        "certified-future-fixture",
    )

    result = engine.calculate(past, candidate)

    p = result["probabilities"]

    require(
        len(p) == 3
        and all(
            math.isfinite(x) and 0 <= x <= 1
            for x in p
        )
        and abs(sum(p) - 1) < 1e-9,
        "Invalid probabilities",
    )

    require(
        result["production_eligible"] is False,
        "Unexpected model eligibility",
    )

    require(
        datetime.now(timezone.utc).timestamp()
        < match.kickoff,
        "Match started during calculation",
    )

    return dict(
        schema="bubus_ucl_single_v31",
        model=MODEL,
        engine_version="UCL-score-v30",
        league="UCL",
        competition=match.competition,
        match_id=str(match.id),
        home=match.home,
        away=match.away,
        kickoff=match.kickoff,
        created_utc=now.isoformat(),
        round=rounds[0],
        snapshot_id=snapshot["snapshot_id"],
        training_before=cutoff.isoformat(),
        history_count=len(past),
        verified_results=snapshot[
            "verified_prior_results"
        ],
        used=result["used"],
        probabilities=dict(
            home=p[0],
            draw=p[1],
            away=p[2],
        ),
        expected_goals=dict(
            home=result["expected_home"],
            away=result["expected_away"],
        ),
        score=list(result["most_likely_score"]),
        score_probability=result["score_probability"],
        over={
            str(k): v
            for k, v in result["over"].items()
        },
        btts=result["btts"],
        production_eligible=False,
    )
