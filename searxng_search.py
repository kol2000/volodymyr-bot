"""Local SearXNG search provider for Bubus."""

import json
import logging
import time
import urllib.request
import urllib.parse
import threading

from urllib.parse import urlsplit


logger = logging.getLogger(__name__)

SEARCH_URL = "http://192.168.1.59:8081/search"

MAX_RESPONSE = 2_000_000
CACHE_TTL = 300
CACHE_LIMIT = 256

CACHE = {}
CACHE_LOCK = threading.Lock()


class SearchError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def search(query, limit=15):
    from explicit_search import PRIVATE
    if PRIVATE.search(query):
        raise SearchError("private_query")
    query = " ".join(query.split())[:300]

    if len(query) < 4:
        raise SearchError("short_query")

    limit = max(1, min(int(limit), 30))

    with CACHE_LOCK:
        cached = CACHE.get(query)

        if cached and time.monotonic() - cached[0] < CACHE_TTL:
            return [dict(row) for row in cached[1][:limit]]

    params = {
        "q": query,
        "format": "json",
        "language": "en-US" if query.isascii() else "ru-RU",
        "engines": "duckduckgo,yahoo",
        "categories": "general",
    }

    url = SEARCH_URL + "?" + urllib.parse.urlencode(params)

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        NoRedirect(),
    )

    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "BubusBot/1.0",
        },
    )

    started = time.monotonic()

    try:
        with opener.open(request, timeout=15) as response:
            raw = response.read(MAX_RESPONSE + 1)

        if len(raw) > MAX_RESPONSE:
            raise SearchError("response_too_large")

        data = json.loads(raw)

        if not isinstance(data, dict):
            raise SearchError("invalid_response")

        results = data.get("results", [])

        if not isinstance(results, list):
            raise SearchError("invalid_results")

    except (OSError, ValueError) as exc:
        raise SearchError("search_unavailable") from exc

    rows = []
    used = set()

    for item in results[:100]:

        if not isinstance(item, dict):
            continue

        url = item.get("url")
        title = item.get("title")

        if not isinstance(url, str):
            continue

        if not isinstance(title, str):
            continue

        if len(url) > 2048:
            continue

        try:
            parts = urlsplit(url)

            if (
                parts.scheme != "https"
                or not parts.hostname
                or parts.username
                or parts.password
                or parts.port not in (None, 443)
            ):
                continue

        except ValueError:
            continue

        if url in used:
            continue

        used.add(url)

        rows.append({
            "title": title[:180],
            "url": url,
        })

        if len(rows) >= 30:
            break

    logger.info(
        "Web search provider=searxng results=%d elapsed=%.3fs",
        len(rows),
        time.monotonic() - started,
    )

    if not rows:
        raise SearchError("empty_results")

    with CACHE_LOCK:
        if len(CACHE) >= CACHE_LIMIT:
            CACHE.pop(next(iter(CACHE)))

        CACHE[query] = (time.monotonic(), rows)

    return [dict(row) for row in rows[:limit]]
