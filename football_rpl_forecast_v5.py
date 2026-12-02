#!/usr/bin/env python3
"""Season-wide RPL research forecasting.

No production integration.
No forecast registration.
"""

from datetime import datetime, date, timezone
from collections import Counter
import hashlib
import json
import math

import football_rpl_adapter_v5 as adapter
import football_rpl_preview_v2 as preview
import football_mega_backtest_v12 as mega
import football_totals_research_v1 as totals

from football_backtest import Fixture

from football_score_distribution_v9 import (
    reweight,
    summarize,
    outcome_probabilities,
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def load_history(snapshot, now):

    games = []
    seen = set()

    def add(day, home, away, gh, ga, source):

        key = (day, home, away)

        require(key not in seen, f"Duplicate match: {key}")
        require(home != away, "Invalid teams")
        require(0 <= gh <= 30, "Invalid home score")
        require(0 <= ga <= 30, "Invalid away score")

        require(
            day <= now.astimezone(adapter.MSK).date(),
            "Future historical result",
        )

        seen.add(key)

        games.append(
            mega.Match(
                day, "RPL", home, away,
                gh, ga, source,
            )
        )

    archive_count = 0

    for row in preview.read_csv(preview.ARCHIVE):

        if row["Season"] in ("2026/2027", "2026-27"):
            continue

        add(
            datetime.strptime(
                row["Date"], "%d/%m/%Y"
            ).date(),
            row["Home"],
            row["Away"],
            int(row["HG"]),
            int(row["AG"]),
            "football-data",
        )

        archive_count += 1

    require(
        archive_count == 3400,
        f"Unexpected archive count: {archive_count}",
    )

    for row in snapshot["results"]:

        require(
            row["verification"] == "calendar_corroborated",
            "Unverified result",
        )

        add(
            date.fromisoformat(row["date"]),
            row["home"],
            row["away"],
            int(row["ft_home"]),
            int(row["ft_away"]),
            row["source"],
        )

    games.sort(key=lambda m: (m.day, m.home, m.away))

    require(
        len(games) == archive_count + len(snapshot["results"]),
        "Historical count mismatch",
    )

    return games


def calculate(snapshot, games, now):

    require(now.tzinfo is not None, "Timezone required")

    require(
        snapshot["schema"] == "bubus_rpl_adapter_v5",
        "Invalid snapshot schema",
    )

    require(
        snapshot["season"] == adapter.SEASON,
        "Invalid season",
    )

    require(
        not snapshot["pending"],
        "Pending fixtures require review",
    )

    as_of = now.astimezone(adapter.MSK).date()

    forecasts = []

    for row in snapshot["upcoming"]:

        kickoff = datetime.fromisoformat(row["kickoff_utc"])

        require(kickoff.tzinfo is not None, "Naive kickoff")

        if kickoff <= now:
            continue

        day = kickoff.astimezone(adapter.MSK).date()

        require(
            day.isoformat() == row["date"],
            "Fixture date mismatch",
        )

        past = [
            game for game in games
            if game.day < min(day, as_of)
        ]

        require(bool(past), "No historical data")

        # Existing four-model RPL engine.
        candidates = preview.calculate_predictions(
            past,
            [row],
        )

        probabilities = {}

        for item in candidates:

            p = (
                item["p_home"],
                item["p_draw"],
                item["p_away"],
            )

            require(
                all(math.isfinite(x) and 0 <= x <= 1 for x in p)
                and abs(sum(p) - 1) < 1e-8,
                "Invalid probability",
            )

            probabilities[item["model"]] = p

        require(
            set(probabilities) == {
                "Elo", "Poisson12", "V2", "V3"
            },
            "Missing candidate model",
        )

        prior = [
            Fixture(
                game.day,
                "RPL",
                game.home,
                game.away,
                (game.gh, game.ga),
            )
            for game in past
        ]

        distribution = totals.score_distribution(
            row["home"],
            row["away"],
            prior,
            "RPL",
            day,
        )

        require(
            distribution is not None,
            "Score distribution unavailable",
        )

        _, _, grid = distribution

        p2 = outcome_probabilities(grid)

        require(
            max(
                abs(a - b)
                for a, b in zip(p2, probabilities["V2"])
            ) < 1e-10,
            "V2 distribution compatibility failure",
        )

        ensemble = tuple(
            0.5 * probabilities["Elo"][i]
            + 0.5 * probabilities["V3"][i]
            for i in range(3)
        )

        probabilities["Ensemble50"] = ensemble

        adjusted = reweight(
            grid, ensemble
        )

        summary = summarize(adjusted)

        forecasts.append(dict(
            schema="bubus_rpl_research_v5",
            season=snapshot["season"],
            round=row["gw"],
            home=row["home"],
            away=row["away"],
            kickoff_utc=kickoff.isoformat(),
            created_utc=now.isoformat(),
            training_before=as_of.isoformat(),
            history_count=len(past),
            snapshot_id=snapshot["snapshot_id"],
            candidate_probabilities=probabilities,
            research_engine="RPL-Ensemble50+coherent-score-v9",
            probabilities=summary["probabilities"],
            expected_goals={
                "home": summary["expected_home"],
                "away": summary["expected_away"],
            },
            score=summary["most_likely_score"],
            score_probability=summary["score_probability"],
            over=summary["over"],
            btts=summary["btts"],
            production_eligible=False,
        ))

    return forecasts


def main():

    snapshot = adapter.load()

    now = datetime.now(timezone.utc)

    archive_before = hashlib.sha256(
        preview.ARCHIVE.read_bytes()
    ).hexdigest()

    games = load_history(snapshot, now)

    forecasts = calculate(snapshot, games, now)

    archive_after = hashlib.sha256(
        preview.ARCHIVE.read_bytes()
    ).hexdigest()

    require(
        archive_before == archive_after,
        "Archive changed during calculation",
    )

    print("\n=== RPL FORECAST V5 ===")
    print("Historical matches:", len(games))
    print("Calculated forecasts:", len(forecasts))
    print("Archive SHA256:", archive_before)

    print(
        "Rounds:",
        dict(Counter(f["round"] for f in forecasts)),
    )

    for row in sorted(
        forecasts,
        key=lambda f: f["kickoff_utc"],
    ):

        print("\n" + "=" * 65)

        print(row["home"], "—", row["away"])
        print("Kickoff:", row["kickoff_utc"])

        for model, p in row["candidate_probabilities"].items():

            print(
                f"{model:12s}",
                f"П1={p[0]:.1%}",
                f"Х={p[1]:.1%}",
                f"П2={p[2]:.1%}",
            )

        print("Expected goals:", row["expected_goals"])
        print("Score:", row["score"])
        print("Score probability:", row["score_probability"])
        print("Over 2.5:", f'{row["over"][2.5]:.1%}')
        print("BTTS:", f'{row["btts"]:.1%}')
        print("History:", row["history_count"])

        json.dumps(
            row,
            ensure_ascii=False,
            allow_nan=False,
        )

    print("\n=== FINAL STATUS ===")
    print("PRODUCTION ELIGIBLE: FALSE")
    print("NO FORECAST REGISTRATION")
    print("NO TELEGRAM MESSAGES")


if __name__ == "__main__":
    main()
