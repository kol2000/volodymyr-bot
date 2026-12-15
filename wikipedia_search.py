"""Wikipedia evidence retrieval v1.1."""

import json
import re
import unicodedata
import urllib.request
import urllib.error
import logging
import time
import threading
from email.utils import parsedate_to_datetime

from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode, quote, urlsplit


VERSION = "1.2.0"

ALLOWED_LANGUAGES = {"ru", "en"}

HEADERS = {
    "User-Agent": "BubusBot/1.1 (personal fact-checking assistant)",
    "Accept": "application/json",
}

STOP_WORDS = {
    "это", "как", "что", "для", "или", "был",
    "была", "были", "есть", "года", "году",
    "год", "кто", "когда", "правда", "факт",
    "проверь", "является", "который",
}


def _api_request(language, **params):
    if language not in ALLOWED_LANGUAGES:
        raise ValueError("Unsupported Wikipedia language")

    host = f"{language}.wikipedia.org"

    params.update({
        "format": "json",
        "formatversion": 2,
    })

    url = f"https://{host}/w/api.php?" + urlencode(params)

    request = urllib.request.Request(url, headers=HEADERS)

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(NoRedirect())

    with opener.open(request, timeout=8) as response:
        final = urlsplit(response.url)

        if final.scheme != "https" or final.hostname != host:
            raise ValueError("Unexpected Wikipedia endpoint")

        raw = response.read(2_000_001)

        if len(raw) > 2_000_000:
            raise ValueError("Wikipedia response too large")

        result = json.loads(raw)

        if "error" in result:
            raise ValueError("Wikipedia API error")

        return result



# Shared API rate limiter and bounded in-memory cache.

logger = logging.getLogger(__name__)

API_LOCK = threading.Lock()
API_CACHE = {}

MIN_INTERVAL = 2.0
CACHE_TTL = 1800
CACHE_MAX_ENTRIES = 256

LAST_REQUEST = 0.0
BLOCKED_UNTIL = 0.0


def api_request(language, **params):
    global LAST_REQUEST, BLOCKED_UNTIL

    key = (
        language,
        tuple(sorted(params.items())),
    )

    with API_LOCK:
        now = time.monotonic()

        cached = API_CACHE.get(key)

        if cached and now - cached[0] < CACHE_TTL:
            return cached[1]

        if now < BLOCKED_UNTIL:
            raise OSError("Wikipedia API cooldown active")

        delay = MIN_INTERVAL - (now - LAST_REQUEST)

        if delay > 0:
            time.sleep(delay)

        LAST_REQUEST = time.monotonic()

        try:
            result = _api_request(language, **params)

        except urllib.error.HTTPError as exc:

            logger.warning(
                "Wikipedia API HTTP %s",
                exc.code,
            )

            if exc.code == 429:
                retry_after = exc.headers.get("Retry-After")
                cooldown = 300

                if retry_after:
                    try:
                        cooldown = max(
                            cooldown, float(retry_after)
                        )
                    except ValueError:
                        try:
                            cooldown = max(
                                cooldown,
                                parsedate_to_datetime(
                                    retry_after
                                ).timestamp() - time.time(),
                            )
                        except (ValueError, TypeError, OverflowError):
                            pass

                BLOCKED_UNTIL = time.monotonic() + cooldown

                logger.warning(
                    "Wikipedia rate limit: cooldown %.0fs",
                    cooldown,
                )

            raise

        finally:
            LAST_REQUEST = time.monotonic()

        if len(API_CACHE) >= CACHE_MAX_ENTRIES:
            API_CACHE.pop(next(iter(API_CACHE)))

        API_CACHE[key] = (
            time.monotonic(),
            result,
        )

        return result


def normalize(text):
    text = unicodedata.normalize("NFD", text.casefold())

    return "".join(
        char for char in text
        if unicodedata.category(char) != "Mn"
    ).replace("ё", "е")


def query_words(text):
    words = re.findall(r"[а-яa-z0-9]+", normalize(text))

    return {
        word for word in words
        if len(word) >= 3 and word not in STOP_WORDS
    }


def search_queries(query):
    query = query.strip()[:300]
    queries = [query]

    normalized = normalize(query)
    years = re.findall(r"\b(?:18|19|20)\d{2}\b", normalized)

    # Target the tournament edition rather than the claim.
    if "чемпионат мира" in normalized and years:
        if "футбол" in normalized or any(
            word in normalized
            for word in ("аргентина", "франция", "сборная")
        ):
            queries.insert(
                0,
                f"Чемпионат мира по футболу {years[0]}"
            )

    simplified = re.sub(
        r"\b(?:выиграла|выиграл|победила|победил|"
        r"получил|получила|является|единственный|"
        r"единственная|победитель|года|году)\b",
        " ",
        query,
        flags=re.I,
    )

    simplified = " ".join(simplified.split())

    if len(simplified) >= 4:
        queries.append(simplified)

    return list(dict.fromkeys(queries))[:2]


def relevant_extract(text, query, limit=2500):
    paragraphs = []

    for line in text.splitlines():
        line = line.strip()

        if len(line) < 70:
            continue

        # Split excessively long paragraphs into smaller fragments.
        if len(line) > 1000:
            sentences = re.split(r"(?<=[.!?])\s+", line)
            paragraphs.extend(sentences)
        else:
            paragraphs.append(line)

    if not paragraphs:
        return text[:limit]

    words = query_words(query)
    years = {w for w in words if w.isdigit()}

    def score(paragraph):
        found = query_words(paragraph)

        matches = words & found
        year_matches = years & found

        return len(matches) + 3 * len(year_matches)

    ranked = sorted(
        enumerate(paragraphs),
        key=lambda item: (-score(item[1]), item[0]),
    )

    selected = []
    remaining = limit

    for index, paragraph in ranked:
        if remaining <= 0:
            break

        if selected and score(paragraph) == 0:
            continue

        fragment = paragraph[:remaining]

        selected.append((index, fragment))
        remaining -= len(fragment) + 2

    selected.sort()

    return "\n\n".join(
        paragraph for _, paragraph in selected
    )[:limit]


def wikipedia_evidence(query, language="ru", limit=3):
    query = query.strip()[:300]
    candidates = {}

    for priority, search_query in enumerate(search_queries(query)):
        try:
            search = api_request(
                language,
                action="query",
                list="search",
                srsearch=search_query,
                srnamespace=0,
                srlimit=5,
            )
        except (OSError, ValueError):
            continue

        for position, item in enumerate(
            search.get("query", {}).get("search", [])
        ):
            pageid = item.get("pageid")

            if type(pageid) is not int:
                continue

            if pageid not in candidates:
                candidates[pageid] = {
                    "pageid": pageid,
                    "title": item.get("title", ""),
                    "priority": priority,
                    "position": position,
                }

    if not candidates:
        return []

    words = query_words(query)
    years = {word for word in words if word.isdigit()}

    def candidate_rank(item):
        title_words = query_words(item["title"])

        return (
            -len(years & title_words),
            item["priority"],
            -len(words & title_words),
            item["position"],
        )

    selected = sorted(
        candidates.values(),
        key=candidate_rank,
    )[:3]

    def read_article(item):
        try:
            response = api_request(
                language,
                action="query",
                prop="extracts",
                explaintext=1,
                exchars=1200,
                pageids=item["pageid"],
                redirects=1,
            )

            pages = response.get("query", {}).get("pages", [])

            if not pages:
                return None

            page = pages[0]

            title = page.get("title", "")
            extract = page.get("extract", "").strip()

            if not title or len(extract) < 200:
                return None

            fragment = relevant_extract(extract, query)

            if len(fragment) < 200:
                return None

            return {
                "title": title,
                "url": (
                    f"https://{language}.wikipedia.org/wiki/"
                    + quote(title.replace(" ", "_"), safe="")
                ),
                "text": fragment,
            }

        except (OSError, ValueError, TypeError, KeyError):
            return None

    with ThreadPoolExecutor(max_workers=1) as executor:
        results = list(executor.map(read_article, selected))

    return [row for row in results if row][:limit]
