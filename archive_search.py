"""Permission-aware full-text search of Telegram history."""

import re
import sqlite3

from pathlib import Path
from contextlib import closing

from media_archive import DATABASE
from archive_recognition import PERMITTED

STOP_WORDS = {
    "бубус", "бубусик", "бубуса",
    "скажи", "расскажи", "напомни",
    "помнишь", "помнить", "вспомни",
    "пожалуйста", "когда", "который",
    "которые", "которого", "вообще",
    "раньше", "тогда", "этого",
    "этот", "были", "было",
    "наши", "нашего", "нашем",
    "чате", "группе", "истории", "что", "про", "как", "обсуждали", "говорили"
}


def terms(query):
    words = re.findall(
        r"[а-яёa-z0-9]+",
        str(query).lower()[:2000]
    )

    result = []

    for word in words:
        if len(word) < 3:
            continue

        if word in STOP_WORDS:
            continue

        if word not in result:
            result.append(word)

    return result[:12]


def expression(query):
    words = terms(query)

    if not words:
        return None

    parts = []

    for word in words:
        prefix = (
            word[:-2]
            if len(word) >= 7 and word.isalpha()
            else word
        )

        parts.append('"' + prefix + '"*')

    return " OR ".join(parts)


def search(chat_id, requester_id, query,
           path=DATABASE, limit=12,
           since=None, until=None):

    if type(chat_id) is not int or chat_id >= 0:
        return []

    if type(requester_id) is not int or requester_id <= 0:
        return []

    match = expression(query)

    if not match:
        return []

    limit = max(1, min(int(limit), 30))

    path = Path(path).resolve()

    if not path.is_file():
        return []

    with closing(sqlite3.connect(
        path.as_uri() + "?mode=ro",
        uri=True,
        timeout=2
    )) as db:

        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")

        allowed = db.execute("""
            SELECT 1
            FROM archive_history_permissions
            WHERE chat_id=? AND user_id=?
              AND allowed=1
        """, (chat_id, requester_id)).fetchone()

        if not allowed:
            return []

        clauses = [
            "archive_fts MATCH ?",
            "m.chat_id=?",
            f"({PERMITTED})"
        ]

        args = [match, chat_id]

        if since is not None:
            clauses.append("m.timestamp>=?")
            args.append(int(since))

        if until is not None:
            clauses.append("m.timestamp<=?")
            args.append(int(until))

        args.append(limit)

        rows = db.execute(f"""
            SELECT
                m.message_id,
                m.timestamp,
                m.sender_name,
                m.text,
                m.reply_to,
                m.origin,
                bm25(archive_fts, 1.0, 0.3) AS rank
            FROM archive_fts
            JOIN archive_messages m
              ON m.row_id=archive_fts.rowid
            WHERE {" AND ".join(clauses)}
            ORDER BY rank ASC, m.timestamp DESC
            LIMIT ?
        """, args).fetchall()

        if db.execute("SELECT 1 FROM sqlite_master WHERE name='archive_visual_fts'").fetchone():
            clauses[0] = "archive_visual_fts MATCH ?"
            images = db.execute(f"""
                SELECT m.message_id, m.timestamp, m.sender_name,
                       trim(coalesce(d.recognized_text,'') || ' ' || coalesce(d.description,'')) AS text,
                       m.reply_to, m.origin, bm25(archive_visual_fts) AS rank
                FROM archive_visual_fts
                JOIN archive_descriptions d ON d.media_id=archive_visual_fts.rowid
                JOIN archive_media a ON a.media_id=d.media_id
                JOIN archive_messages m ON m.row_id=a.message_row
                WHERE d.status='done' AND {" AND ".join(clauses)}
                ORDER BY rank, m.timestamp DESC LIMIT ?
            """, args).fetchall()
        else:
            images = []
        # Alternate independent indexes, whose BM25 scales are unrelated.
        hits = {}
        for i in range(max(len(rows), len(images))):
            for source, media in ((rows, False), (images, True)):
                if i < len(source):
                    hit = source[i]
                    hits.setdefault(hit["message_id"], (hit, media))
        return [
            {
                "media": media,
                "message_id": row["message_id"],
                "timestamp": row["timestamp"],
                "sender_name": row["sender_name"],
                "text": row["text"][:1500],
                "reply_to": row["reply_to"],
                "origin": row["origin"]
            }
            for row, media in list(hits.values())[:limit]
        ]
