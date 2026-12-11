"""Conservative Sports.ru fallback selection."""

from live_football import announced_score
from sports_identity import same_match, preserve_identity
from sports_transition import new_goals


def select_fallback(incoming, original, previous, now):
    if not same_match(incoming, original):
        return None, "identity_mismatch"

    if not 0 <= now - incoming.kickoff < 6 * 3600:
        return None, "outside_live_window"

    if incoming.status not in (
        "live", "break", "finished"
    ):
        return None, "unsupported_status"

    if not incoming.checked or not (
        0 <= now - incoming.checked <= 60
    ):
        return None, "observation_expired"

    if previous:
        if (
            previous.get("status") == "finished"
            and incoming.status != "finished"
        ):
            return None, "status_regression"

        if previous.get("checked", 0) > incoming.checked:
            return None, "older_observation"

        old_score = previous.get("score")
        current = [incoming.home_score, incoming.away_score]

        if (
            isinstance(old_score, (list, tuple))
            and len(old_score) == 2
            and all(type(n) is int for n in old_score)
            and all(type(n) is int for n in current)
            and any(a < b for a, b in zip(current, old_score))
        ):
            return None, "observed_score_regression"

        published = announced_score(previous)
    else:
        # No confirmed publication history:
        # establish a baseline, never replay old goals.
        published = (
            incoming.home_score,
            incoming.away_score
        )

    goals = new_goals(incoming, published)

    if goals is None:
        return None, "unverified_score_transition"

    return preserve_identity(
        incoming, original
    ), "baseline" if not previous else "accepted"


def merge_observations(primary, incoming, originals,
                       seen, now):
    result = {match.id: match for match in primary}
    decisions = []

    for sports in incoming:
        candidates = [
            match for match in originals
            if same_match(sports, match)
        ]

        if len(candidates) != 1:
            decisions.append(
                (sports.id, "ambiguous_or_missing")
            )
            continue

        original = candidates[0]

        if original.id in result:
            decisions.append(
                (original.id, "primary_available")
            )
            continue

        mapped, reason = select_fallback(
            sports,
            original,
            seen.get(original.id),
            now
        )

        decisions.append((original.id, reason))

        if mapped is not None:
            result[mapped.id] = mapped

    return list(result.values()), decisions
