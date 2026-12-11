"""Conservative cross-provider scoring transition validation."""


def valid_score(score):
    return (
        isinstance(score, (list, tuple))
        and len(score) == 2
        and all(
            type(n) is int and 0 <= n <= 30
            for n in score
        )
    )


def new_goals(match, announced):
    """Return only goals after the already announced score.

    None means the transition cannot be verified.
    An empty tuple means there are no new goals.
    """

    if match.status not in (
        "live", "break", "finished"
    ):
        return None

    current = (
        match.home_score,
        match.away_score
    )

    if not valid_score(current):
        return None

    if not valid_score(announced):
        return None

    announced = tuple(announced)

    if any(
        current[i] < announced[i]
        for i in (0, 1)
    ):
        return None

    previous = (0, 0)
    chain = [previous]
    ids = set()

    for goal in match.goals:

        if not valid_score(goal.score):
            return None

        if (
            not goal.id
            or goal.id in ids
            or not goal.player
        ):
            return None

        ids.add(goal.id)

        score = tuple(goal.score)

        delta = (
            score[0] - previous[0],
            score[1] - previous[1]
        )

        if delta not in ((1, 0), (0, 1)):
            return None

        chain.append(score)
        previous = score

    if previous != current:
        return None

    if announced not in chain:
        return None

    position = chain.index(announced)

    return tuple(match.goals[position:])
