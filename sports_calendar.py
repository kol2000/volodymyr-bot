"""Bounded Sports.ru calendar discovery and caching."""

import json
import time
import threading
import urllib.request

from datetime import datetime, date
from html.parser import HTMLParser
from urllib.parse import urlsplit

from live_football import Match, FootballError
from sports_identity import competition_key

URL = "https://www.sports.ru/football/match/"

CACHE_TTL = 300
MAX_STALE = 1800
MAX_BYTES = 5_000_000

TOURNAMENTS = {
    "la-liga": "laliga",
    "seria-a": "seriea",
    "bundesliga": "bundesliga",
    "ligue-1": "ligue1",
    "premier-league": "epl",
    "rfpl": "rpl",
    "ucl": "ucl",
    "uel": "uel",
    "uecl": "uecl"
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise FootballError("sports_calendar_redirect")


class JsonLDParser(HTMLParser):

    def __init__(self):
        super().__init__()
        self.active = False
        self.buffer = []
        self.documents = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.active = (
                dict(attrs).get("type")
                == "application/ld+json"
            )
            self.buffer = []

    def handle_data(self, data):
        if self.active:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.active:
            self.active = False
            try:
                self.documents.append(
                    json.loads("".join(self.buffer))
                )
            except ValueError:
                pass


def fetch_calendar(day=None):
    if day is not None and type(day) is not date:
        raise ValueError("Invalid calendar date")

    url = URL if day is None else URL + day.isoformat() + "/"
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "BubusResearch/1.0",
            "Accept": "text/html"
        }
    )

    opener = urllib.request.build_opener(NoRedirect())

    with opener.open(request, timeout=20) as response:
        raw = response.read(MAX_BYTES + 1)

    if len(raw) > MAX_BYTES:
        raise FootballError("sports_calendar_too_large")

    return raw.decode("utf-8")


def valid_url(url):
    parsed = urlsplit(url)

    return (
        parsed.scheme == "https"
        and parsed.netloc == "www.sports.ru"
        and not parsed.query
        and not parsed.fragment
    )


def parse_calendar(html):
    parser = JsonLDParser()
    parser.feed(html)
    parser.close()

    documents = [
        item for item in parser.documents
        if isinstance(item, dict)
        and item.get("@type") == "ItemList"
        and isinstance(item.get("itemListElement"), list)
        and any(
            isinstance(entry, dict)
            and isinstance(entry.get("item"), dict)
            and entry["item"].get("@type") == "SportsEvent"
            for entry in item["itemListElement"]
        )
    ]

    if len(documents) != 1:
        raise FootballError("sports_calendar_missing_or_ambiguous")

    matches = {}

    for entry in documents[0]["itemListElement"]:
        try:
            row = entry["item"]

            if row.get("@type") != "SportsEvent":
                continue

            tournament = row["superEvent"]

            if not valid_url(tournament["url"]):
                continue

            slug = urlsplit(
                tournament["url"]
            ).path.rstrip("/").split("/")[-1]

            expected = TOURNAMENTS.get(slug)

            if not expected:
                continue

            if competition_key(tournament["name"]) != expected:
                continue

            if not valid_url(row["url"]):
                continue

            if not urlsplit(row["url"]).path.startswith(
                "/football/match/"
            ):
                continue

            start = datetime.fromisoformat(
                row["startDate"]
            )

            if start.tzinfo is None:
                continue

            home = row["homeTeam"]["name"]
            away = row["awayTeam"]["name"]

            if not home or not away or home == away:
                continue

            match = Match(
                id=row["url"],
                competition=tournament["name"],
                home=home,
                away=away,
                kickoff=start.timestamp(),
                status="scheduled",
                label="",
                home_score=None,
                away_score=None,
                url=row["url"],
                source="Sports.ru"
            )

            key = (match.url, match.kickoff)

            if key in matches and matches[key] != match:
                raise FootballError(
                    "sports_calendar_conflicting_entry"
                )

            matches[key] = match

        except (KeyError, TypeError, ValueError):
            continue

    return sorted(
        matches.values(),
        key=lambda m: (m.kickoff, m.id)
    )


class CalendarCache:

    def __init__(self, fetcher=fetch_calendar, clock=time.time):
        self.fetch = fetcher
        self.clock = clock
        self.lock = threading.Lock()
        self.matches = []
        self.checked = None
        self.attempted = None
        self.last_error = ""

    def __call__(self):
        with self.lock:
            now = self.clock()

            if (
                self.attempted is None
                or now - self.attempted >= (60 if self.last_error else CACHE_TTL)
            ):
                self.attempted = now

                try:
                    fresh = parse_calendar(
                        self.fetch()
                    )

                    observed = self.clock()

                    retained = {
                        (m.url, m.kickoff): m
                        for m in self.matches
                        if 0 <= observed - m.kickoff < 6 * 3600
                    }

                    for match in fresh:
                        retained[(match.url, match.kickoff)] = match

                    self.matches = sorted(
                        retained.values(),
                        key=lambda m: (m.kickoff, m.id)
                    )

                    self.checked = observed
                    self.last_error = ""

                except Exception as error:
                    self.last_error = type(error).__name__

            if (
                self.checked is None
                or not 0 <= self.clock() - self.checked <= MAX_STALE
            ):
                raise FootballError(
                    "sports_calendar_unavailable"
                )

            return list(self.matches)


class DatedCalendar:

    def __init__(self, fetcher=fetch_calendar, clock=time.time):
        self.fetch = fetcher
        self.clock = clock
        self.caches = {}
        self.lock = threading.Lock()

    def __call__(self, day):
        if type(day) is not date:
            raise ValueError("Invalid calendar date")

        with self.lock:
            self.caches = {
                d: cache
                for d, cache in self.caches.items()
                if abs((d - day).days) <= 2
            }

            if day not in self.caches:
                self.caches[day] = CalendarCache(
                    fetcher=lambda: self.fetch(day),
                    clock=self.clock
                )

            cache = self.caches[day]

        return cache()
