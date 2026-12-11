"""Conservative cross-provider football match identity."""

from dataclasses import replace
import re
from soccer365_football import live_identity

COMPETITIONS = {
    "ла лига испания": "laliga",
    "ла лига": "laliga",
    "чемпионат испании": "laliga",
    "серия а италия": "seriea",
    "серия а": "seriea",
    "чемпионат италии": "seriea",
    "бундеслига германия": "bundesliga",
    "бундеслига": "bundesliga",
    "чемпионат германии": "bundesliga",
    "лига 1 франция": "ligue1",
    "лига 1": "ligue1",
    "чемпионат франции": "ligue1",
    "премьер-лига англия": "epl",
    "апл": "epl",
    "чемпионат англии": "epl",
    "рпл": "rpl",
    "премьер-лига россия": "rpl",
    "чемпионат россии": "rpl",
    "кубок россии": "russian_cup",
    "лига чемпионов": "ucl",
    "лига европы": "uel",
    "лига конференций": "uecl",
}


def competition_key(value):

    import re as _re

    if _re.fullmatch(
        r"премьер-лига англия \(апл\)(?: \d{4}/\d{4})?",
        " ".join(str(value).casefold().split())
    ):
        return "epl"

    value = " ".join(
        value.casefold().split()
    )
    value = re.sub(r"\s+\d{4}/\d{4}$", "", value)
    return COMPETITIONS.get(value)


def same_match(a, b):
    ca = competition_key(a.competition)
    cb = competition_key(b.competition)

    if not ca or ca != cb:
        return False

    if abs(a.kickoff - b.kickoff) > 300:
        return False

    ah = live_identity(a.home)
    aa = live_identity(a.away)
    bh = live_identity(b.home)
    ba = live_identity(b.away)

    return bool(
        ah and aa and bh and ba
        and ah == bh
        and aa == ba
        and ah != aa
    )


def unique_match(incoming, known):
    candidates = [
        match for match in known
        if same_match(incoming, match)
    ]

    if len(candidates) != 1:
        return None

    return candidates[0]


def preserve_identity(incoming, original):
    if not same_match(incoming, original):
        raise ValueError("sports_identity_mismatch")

    return replace(
        incoming,
        id=original.id,
        home=original.home,
        away=original.away,
        competition=original.competition,
        kickoff=original.kickoff
    )
