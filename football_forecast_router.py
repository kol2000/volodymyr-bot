"""Strict mathematical forecast routing.

No legacy fallback.
No language-model-generated scores.
No database or Telegram writes.
"""

import math
from datetime import datetime, timezone

from football_soccer365_v8_mapping_v1 import LEAGUES
from football_forecast_v8_single import (
    calculate_match,
    V8Unavailable,
)


class ForecastUnavailable(Exception):
    """No suitable mathematical forecast is available."""


RPL_COMPETITIONS = frozenset({
    "Премьер-лига России",
})


UCL_COMPETITIONS = frozenset({
    "Лига чемпионов УЕФА",
})


def family_for_competition(competition):

    if competition in LEAGUES:
        return "V8"

    if competition in RPL_COMPETITIONS:
        return "RPL-Ensemble50"

    if competition in UCL_COMPETITIONS:
        return "UCL-Poisson12-or-Elo"

    from football_expansion_model import family, FAMILIES
    expansion = family(competition)
    if expansion:
        return FAMILIES[expansion]

    return "legacy"


def supported(match):
    return family_for_competition(
        match.competition
    ) != "legacy"


def calculate(match, now=None):

    now = now or datetime.now(timezone.utc)

    if now.tzinfo is None:
        raise ValueError("Timezone required")

    if match.status != "scheduled":
        raise ForecastUnavailable("Match is not scheduled")

    if (
        type(match.kickoff) not in (int, float)
        or not math.isfinite(match.kickoff)
        or match.kickoff <= now.timestamp()
    ):
        raise ForecastUnavailable("Invalid or past kickoff")

    if not supported(match):
        raise ForecastUnavailable(
            "Specialized competition model unavailable"
        )

    family = family_for_competition(
        match.competition
    )

    try:
        if family == "RPL-Ensemble50":

            from football_rpl_single_v5 import (
                calculate_match as calculate_rpl,
            )

            record = calculate_rpl(match, now=now)

        elif family == "UCL-Poisson12-or-Elo":

            from football_ucl_single_v31 import (
                calculate_match as calculate_ucl,
            )

            record = calculate_ucl(match, now=now)

        elif family in ("UEL-Math-v1", "RussianCup-Math-v1", "National-Math-v1"):
            from football_expansion_model import calculate_match as calculate_expansion
            record = calculate_expansion(match, now=now)
        else:
            record = calculate_match(match, now=now)

    except (V8Unavailable, RuntimeError, OSError, ValueError) as error:
        raise ForecastUnavailable(
            str(error)
        ) from error

    if record.get("model") != family:
        raise ForecastUnavailable("Unexpected model")

    expected_league = (
        "RPL" if family == "RPL-Ensemble50"
        else "UCL" if family == "UCL-Poisson12-or-Elo"
        else "UEL" if family == "UEL-Math-v1"
        else "CUP" if family == "RussianCup-Math-v1"
        else "NATIONAL" if family == "National-Math-v1"
        else LEAGUES[match.competition]
    )

    if record.get("league") != expected_league:
        raise ForecastUnavailable("League mismatch")

    if record.get("production_eligible") is not False:
        raise ForecastUnavailable("Unexpected eligibility")

    for field in ("competition", "home", "away", "kickoff"):
        if record.get(field) != getattr(match, field):
            raise ForecastUnavailable("Forecast identity mismatch")

    if record.get("match_id") != str(match.id):
        raise ForecastUnavailable("Match ID mismatch")

    probabilities = record["probabilities"]

    values = [
        probabilities[key]
        for key in ("home", "draw", "away")
    ]

    if not all(
        type(x) in (int, float)
        and math.isfinite(x)
        and 0 <= x <= 1
        for x in values
    ):
        raise ForecastUnavailable("Invalid probabilities")

    if abs(sum(values) - 1) > 0.001:
        raise ForecastUnavailable("Invalid probability sum")

    return record
