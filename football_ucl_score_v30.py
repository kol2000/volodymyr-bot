#!/usr/bin/env python3
"""Experimental coherent UCL Poisson12/Elo score model."""

import math

import football_mega_backtest_v12 as m
import football_forward_ucl_v15 as v15
import football_score_distribution_v9 as v9


def poisson_rates(history, match):

    prior = sorted(
        (
            game for game in history
            if game.league == "UCL"
            and 0 < (match.day - game.day).days <= 365
        ),
        key=lambda game: game.day,
    )

    home = [
        game for game in prior
        if match.home in (game.home, game.away)
    ][-12:]

    away = [
        game for game in prior
        if match.away in (game.home, game.away)
    ][-12:]

    if len(home) < 5 or len(away) < 5:
        return None

    def rate(team, games):

        scores = [
            (game.gh, game.ga)
            if game.home == team
            else (game.ga, game.gh)
            for game in games
        ]

        return (
            sum(x for x, y in scores) / len(scores),
            sum(y for x, y in scores) / len(scores),
        )

    h = rate(match.home, home)
    a = rate(match.away, away)

    return (
        max(.15, min(4.5, (h[0] + a[1]) / 2 * 1.10)),
        max(.15, min(4.5, (a[0] + h[1]) / 2 * .90)),
    )


def poisson_grid(lh, la):

    if not all(
        math.isfinite(x) and 0 < x <= 4.5
        for x in (lh, la)
    ):
        raise ValueError("Invalid goal rates")

    ph = [
        math.exp(-lh) * lh**i / math.factorial(i)
        for i in range(12)
    ]

    pa = [
        math.exp(-la) * la**i / math.factorial(i)
        for i in range(12)
    ]

    grid = {
        (i, j): x*y
        for i, x in enumerate(ph)
        for j, y in enumerate(pa)
    }

    total = sum(grid.values())

    return {
        score: p / total
        for score, p in grid.items()
    }


def fallback_rates(history, match):

    prior = [
        game for game in history
        if game.league == "UCL"
        and 0 < (match.day - game.day).days <= 365
    ]

    if len(prior) < 50:
        raise ValueError("Insufficient UCL scoring history")

    return (
        max(.15, min(4.5,
            sum(game.gh for game in prior) / len(prior)
        )),
        max(.15, min(4.5,
            sum(game.ga for game in prior) / len(prior)
        )),
    )


def calculate(history, match):

    if match.league != "UCL":
        raise ValueError("UCL fixtures only")

    if match.home == match.away:
        raise ValueError("Invalid fixture")

    past = sorted(
        (
            game for game in history
            if game.league == "UCL"
            and game.day < match.day
        ),
        key=lambda game: game.day,
    )

    ratings = v15.ratings_before(past, match.day)

    elo = m.elo_probs(
        ratings[match.home],
        ratings[match.away],
    )

    rates = poisson_rates(past, match)

    if rates is not None:

        target = m.poisson1(past, match)

        grid = poisson_grid(*rates)

        actual = v9.outcome_probabilities(grid)

        if max(
            abs(a-b)
            for a, b in zip(actual, target)
        ) > 1e-10:
            raise ValueError("Poisson12 parity failure")

        used = "Poisson12"

    else:

        rates = fallback_rates(past, match)

        target = elo

        grid = poisson_grid(*rates)

        grid = v9.reweight(grid, target)

        used = "Elo"

    result = v9.summarize(grid)

    result.update(
        model="UCL-Poisson12-or-Elo",
        score_model="UCL-score-v30",
        used=used,
        history_count=len(past),
        base_goal_rates=rates,
        production_eligible=False,
    )

    return result
