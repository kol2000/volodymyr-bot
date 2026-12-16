"""Public web evidence extraction for Bubus."""

import re
from html.parser import HTMLParser

from wikipedia_search import query_words


def clean_public_text(text):
    """Preserve factual numbers while hiding obvious secrets."""

    text = re.sub(
        r'\b\d{6,12}:[A-Za-z0-9_-]{25,}\b',
        '[токен]',
        text,
    )

    text = re.sub(
        r'https?://\S+',
        '[ссылка]',
        text,
    )

    text = re.sub(
        r'\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b',
        '[почта]',
        text,
    )

    text = re.sub(
        r'(?<!\w)\+\d[\d ()-]{8,}\d(?!\w)',
        '[номер]',
        text,
    )

    return text


class EvidenceArticle(HTMLParser):

    SKIP_TAGS = {
        "script", "style", "nav", "footer",
        "header", "noscript", "svg", "aside",
        "form", "button", "iframe", "template",
    }

    BLOCK_TAGS = {
        "p", "div", "section", "article", "main",
        "h1", "h2", "h3", "h4", "li", "tr",
        "blockquote", "br",
    }

    VOID_TAGS = {
        "area", "base", "br", "col", "embed",
        "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr",
    }

    def __init__(self, markup):
        super().__init__(convert_charrefs=True)

        self.stack = []
        self.parts = []
        self.main_parts = []
        self.article_parts = []
        self.title = []
        self.table_depth = 0
        self.published = ''
        self.modified = ''

        self.feed(markup)

    def flags(self):
        return (
            any(row[1] for row in self.stack),
            any(row[0] == "main" for row in self.stack),
            any(row[0] == "article" for row in self.stack),
        )

    def append(self, text):
        skip, main, article = self.flags()

        if skip:
            return

        self.parts.append(text)

        if main:
            self.main_parts.append(text)

        if article:
            self.article_parts.append(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('meta', 'time'):
            key = (attrs.get('property') or attrs.get('name') or attrs.get('itemprop') or '').lower()
            value = (attrs.get('content') or attrs.get('datetime') or '')[:40]
            if key in ('article:published_time', 'datepublished', 'pubdate', 'date') and not self.published:
                self.published = value
            if key in ('article:modified_time', 'datemodified', 'last-modified') and not self.modified:
                self.modified = value

        if tag == "tr":
            self.table_depth += 1

        if tag in {"td", "th"}:
            self.append(" | ")

        skip = (
            tag in self.SKIP_TAGS
            or "hidden" in attrs
            or attrs.get("aria-hidden") == "true"
        )

        if tag in self.BLOCK_TAGS:
            if not self.table_depth or tag == "tr":
                self.append("\n")

        if tag not in self.VOID_TAGS:
            self.stack.append((tag, skip))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

        if tag not in self.VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "tr":
            self.table_depth = max(
                0, self.table_depth - 1
            )

        if tag in self.BLOCK_TAGS:
            if not self.table_depth or tag == "tr":
                self.append("\n")

        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if any(row[0] == "title" for row in self.stack):
            self.title.append(data)

        data = " ".join(data.split())

        if data:
            self.append(data)

    @staticmethod
    def normalize(parts):
        text = " ".join(parts)

        lines = [
            " ".join(line.split())
            for line in text.splitlines()
        ]

        return "\n".join(
            line for line in lines if line
        )[:100000]

    def text(self):
        for parts in (
            self.article_parts,
            self.main_parts,
            self.parts,
        ):
            text = self.normalize(parts)

            if len(text) >= 300:
                return text

        return self.normalize(self.parts)



def evidence_words(text):
    words = query_words(text)
    expanded = set(words)

    for word in words:
        if len(word) >= 5 and not word.isdigit():
            if word[-1] in "аеёиоуыэюя":
                expanded.add(word[:-1])

    return expanded


def select_evidence(text, query, limit=2500):
    words = evidence_words(query)
    years = {word for word in words if word.isdigit()}

    fragments = []

    for line in text.splitlines():

        line = line.strip()

        if len(line) < 15:
            continue

        sentences = re.split(
            r"(?<=[.!?])\s+",
            line,
        )

        for sentence in sentences:
            if len(sentence) >= 15:
                fragments.append(sentence)

    if not fragments:
        return ""

    def score(fragment):
        found = evidence_words(fragment)

        return (
            len(words & found)
            + 3 * len(years & found)
        )

    ranked = sorted(
        enumerate(fragments),
        key=lambda item: (-score(item[1]), item[0]),
    )

    selected = []
    remaining = limit
    seen = set()

    for index, fragment in ranked:

        if score(fragment) == 0:
            continue

        normalized = fragment.casefold()

        if normalized in seen:
            continue

        if len(fragment) + 2 > remaining:
            continue

        seen.add(normalized)
        selected.append((index, fragment))
        remaining -= len(fragment) + 2

        if remaining < 50:
            break

    # A short factual sentence often has the value or qualification in the next sentence.
    if selected and limit - remaining < 70:
        anchor = selected[0][0]
        for i in (anchor + 1, anchor - 1):
            if 0 <= i < len(fragments):
                adjacent = fragments[i]
                if adjacent.casefold() not in seen and len(adjacent)+2 <= remaining:
                    selected.append((i, adjacent))
                    break
    selected.sort()

    return "\n\n".join(
        fragment for _, fragment in selected
    )


def source_group(host):
    host = host.lower().removeprefix("www.")

    if host == "wikipedia.org" or host.endswith(
        ".wikipedia.org"
    ):
        return "wikipedia.org"

    return host


def evidence_is_relevant(text, query):
    """Reject fragments with insufficient lexical relevance."""

    if len(text.strip()) < 70:
        return False

    # Inflected forms of the same word must not count as two independent matches.
    wanted = query_words(query) - {'сегодня','вчера','сейчас','сечас','новости','какой','какая',
                                  'какие','сколько','текущий','последние','верно','today','yesterday'}
    found = evidence_words(text)

    if not wanted:
        return False

    matches = {word for word in wanted if evidence_words(word) & found}

    if len(matches) < min(2, len(wanted)):
        return False

    years = {
        word for word in wanted
        if word.isdigit()
        and len(word) == 4
        and 1800 <= int(word) <= 2100
    }

    if years and not years.issubset(found):
        return False

    return True
