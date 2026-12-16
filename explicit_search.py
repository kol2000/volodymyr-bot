"""Explicit public web search requests."""

import re


ADDRESS = re.compile(
    r"^\s*(?:бубус|бубс|бубуська|володька|"
    r"володько|володя)\b[\s,!:—–-]*",
    re.I,
)

VERIFY = re.compile(
    r"^(?:пожалуйста\s*,?\s*)?"
    r"(?:проверь(?:те)?|перепроверь|проверяй)"
    r"\s*[,:\-]?\s*"
    r"(?:(?:правда\s+ли|верно\s+ли|"
    r"действительно\s+ли|этот\s+факт|"
    r"информацию|утверждение|факт)"
    r"\s*[,:\-]?\s*)?"
    r"(?:что\s+)?",
    re.I,
)

SEARCH = re.compile(
    r"^(?:пожалуйста\s*,?\s*)?"
    r"(?:найди|поищи|погугли|загугли|"
    r"поищи-ка|посмотри|узнай)"
    r"\s*"
    r"(?:(?:в\s+интернете|в\s+сети|"
    r"в\s+гугле|в\s+google|"
    r"информацию|сведения)"
    r"\s*[,:\-]?\s*)?",
    re.I,
)

PUBLIC_SEARCH_MARKER = re.compile(
    r"\b(?:интернет\w*|в\s+сети|"
    r"гугл\w*|google|погугли|загугли)\b",
    re.I,
)

PRIVATE = re.compile(
    r"\[(?:ссылка|почта|номер|токен)\]|"
    r"\b(?:password|passwd|secret|bearer|authorization|cookie|api[_ -]?key|access[_ -]?token|"
    r"секрет\w*|паспорт\w*|телефон\w*|снилс|адрес\s+проживания|личн\w+\s+переписк\w*)\b|"
    r"\b(?:sk-|ghp_|github_pat_)[a-z0-9_-]{10,}|\b[a-z0-9_-]{32,}\b|"
    r"\b(?:[a-f0-9]{0,4}:){3,}[a-f0-9:]+\b|"
    r"@|https?://|"
    r"\b(?:мой|моя|мо[её]|мои|меня|мне|"
    r"тебя|ти|ты|наш\w*|чат\w*|"
    r"парол\w*|токен\w*|ключ\w*|"
    r"кошел[её]к\w*)\b|"
    r"(?:\d{1,3}\.){3}\d{1,3}|"
    r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b|"
    r"(?<!\w)\+?\d[\d ()-]{8,}\d(?!\w)",
    re.I,
)


def explicit_search_request(text, addressed=False):

    if not addressed or not isinstance(text, str):
        return None

    body = ADDRESS.sub("", text.strip(), count=1)
    body = body.strip(" ,:—–-")

    match = VERIFY.match(body)

    if match:
        query = body[match.end():]
        question = False

        if re.match(
            r"^(?:кто|когда|где|сколько|"
            r"какой|какая|какие|как|почему)\b",
            query,
            re.I,
        ):
            question = True

    else:
        match = SEARCH.match(body)

        if not match:
            return None

        # Do not interpret ordinary "find" requests
        # as consent to publish a query on the web.
        if not PUBLIC_SEARCH_MARKER.search(body):
            return None

        query = body[match.end():]
        question = True

    query = " ".join(query.split())
    query = query.strip(" ,:—–-?.!")

    if len(query) < 8:
        return None

    if PRIVATE.search(query):
        return {
            "kind": "fixed",
            "text": (
                "не буду отправлять личные данные "
                "в интернет уточни публичный вопрос"
            ),
        }

    if len(re.findall(r"[а-яёa-z]{3,}", query, re.I)) < 2:
        return None

    return {
        "kind": "factcheck",
        "query": query[:300],
        "explicit_lookup": True,
        "question": question,
    }
