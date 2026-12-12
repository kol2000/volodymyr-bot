"""Conservative restoration of previously recorded goal timelines."""

import json
import re
import sqlite3

from contextlib import closing
from dataclasses import replace
from pathlib import Path

from live_football import Goal


class TimelineError(Exception):
    pass


def goal_identity(goal):
    return (
        goal.id,
        tuple(goal.score),
        goal.minute,
        goal.player,
        goal.kind,
    )


def parse_timeline(raw, final, match_id):

    if not isinstance(raw, list):
        return None

    if len(raw) != sum(final):
        return None

    previous = (0, 0)
    ids = set()
    result = []

    for item in raw:

        try:
            score = tuple(item["score"])

            if len(score) != 2:
                return None

            if any(type(n) is not int or n < 0 for n in score):
                return None

            delta = tuple(
                a - b for a, b in zip(score, previous)
            )

            if delta not in ((1, 0), (0, 1)):
                return None

            if any(a > b for a, b in zip(score, final)):
                return None

            if not all(
                isinstance(item.get(k), str) and item[k].strip()
                for k in ("id", "minute", "player", "kind")
            ):
                return None

            if not item["id"].startswith(match_id + ":"):
                return None

            if item["id"] in ids:
                return None

            if not re.fullmatch(
                r"\d{1,3}(?:\+\d{1,2})?[′’'`]",
                item["minute"],
            ):
                return None

            description = item.get("description", "")

            if not isinstance(description, str):
                return None

            goal = Goal(
                id=item["id"],
                score=score,
                minute=item["minute"],
                player=item["player"],
                kind=item["kind"],
                description=description,
            )

            ids.add(goal.id)
            result.append(goal)
            previous = score

        except (KeyError, TypeError, ValueError):
            return None

    if previous != final:
        return None

    return tuple(result)


def restore(match, path, chat_id, *, allow_partial=False):

    if match.status != "finished":
        raise TimelineError("match_not_finished")

    final = (match.home_score, match.away_score)

    if any(type(n) is not int or n < 0 for n in final):
        raise TimelineError("invalid_final_score")

    if match.goals or sum(final) == 0:
        return match

    if not match.id.startswith("s365:"):
        raise TimelineError("unsupported_source")

    variants = {}

    with closing(sqlite3.connect(
        Path(path).resolve().as_uri() + "?mode=ro",
        uri=True,
    )) as db:

        rows = db.execute("""
            SELECT payload
            FROM goal_video_jobs
            WHERE chat_id=? AND match_id=?
            ORDER BY created DESC
        """, (chat_id, match.id)).fetchall()

    for (raw,) in rows:

        try:
            job = json.loads(raw)
        except (ValueError, TypeError):
            continue

        if not isinstance(job, dict):
            continue

        if (
            job.get("home") != match.home
            or job.get("away") != match.away
            or job.get("kickoff") != match.kickoff
            or job.get("competition") != match.competition
            or job.get("match_score") != list(final)
        ):
            continue

        timeline = parse_timeline(
            job.get("match_goals"),
            final,
            match.id,
        )

        if timeline is None:
            continue

        identity = tuple(
            goal_identity(g) for g in timeline
        )

        variants.setdefault(identity, timeline)

    if not variants:
        raise TimelineError("no_complete_timeline")

    timeline = next(iter(variants.values()))
    if len(variants) > 1:
        disputed = set()
        # Keep a complete observed snapshot, never splice different fixtures.
        # Only the elapsed vs started minute may vary. A disputed own goal
        # cannot supply a scorer for an automatic attachment.
        for column in zip(*variants.values()):
            if len({(g.id, tuple(g.score)) for g in column}) != 1:
                raise TimelineError("conflicting_timelines")
            minutes = [g.minute[:-1] for g in column]
            if len(set(minutes)) > 1 and (any('+' in m for m in minutes)
                    or max(map(int, minutes)) - min(map(int, minutes)) > 1):
                raise TimelineError("conflicting_timelines")
            if len({(g.player, g.kind) for g in column}) != 1:
                if {g.kind for g in column} != {'own-goal', 'goal'}:
                    raise TimelineError("conflicting_timelines")
                if not allow_partial:
                    raise TimelineError("disputed_own_goal")
                disputed.add(column[0].id)
        if any([int(g.minute[:-1].split('+')[0]) for g in seq] !=
               sorted(int(g.minute[:-1].split('+')[0]) for g in seq)
               for seq in variants.values()):
            raise TimelineError("conflicting_timelines")

        # Never present a disputed scorer as a verified event to clip matching.
        timeline = tuple(g for g in timeline if g.id not in disputed)
    return replace(match, goals=timeline)
