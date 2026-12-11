"""Independent live Telegram archive and persistent media queue."""

import sqlite3
import time
from pathlib import Path

from media_archive import DATABASE, initialize

MAX_FILE_SIZE = 20 * 1024 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS archive_permissions (
    chat_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    allowed INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY(chat_id, user_id)
);

CREATE TABLE IF NOT EXISTS archive_download_jobs (
    job_id INTEGER PRIMARY KEY,
    message_row INTEGER NOT NULL
        REFERENCES archive_messages(row_id),
    media_type TEXT NOT NULL,
    file_id TEXT NOT NULL,
    file_unique_id TEXT,
    file_size INTEGER,
    mime_type TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    retry_after INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    UNIQUE(message_row, media_type)
);

CREATE INDEX IF NOT EXISTS archive_download_pending
ON archive_download_jobs(status, retry_after, created_at);
"""


def initialize_live(path=DATABASE):
    initialize(path)

    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)


def select_media(message):
    photos = message.get("photo") or []

    if photos:
        return "photo", photos[-1]

    for key in (
        "animation",
        "video",
        "video_note",
        "sticker",
        "voice",
        "audio",
        "document"
    ):
        media = message.get(key)

        if isinstance(media, dict):
            return key, media

    return None, None


def capture(message, target_chat, path=DATABASE):
    chat = message.get("chat") or {}
    sender = message.get("from") or {}

    chat_id = chat.get("id")
    user_id = sender.get("id")
    message_id = message.get("message_id")

    if (
        type(target_chat) is not int
        or target_chat >= 0
        or chat_id != target_chat
        or chat.get("type") not in ("group", "supergroup")
        or type(user_id) is not int
        or user_id <= 0
        or type(message_id) is not int
        or message_id <= 0
        or sender.get("is_bot")
        or message.get("sender_chat")
        or message.get("has_protected_content")
        or chat.get("has_protected_content")
    ):
        return "ignored"

    timestamp = message.get("date")

    if type(timestamp) is not int or timestamp <= 0:
        return "ignored"

    text = message.get("text") or message.get("caption") or ""

    # Do not archive control/privacy commands.
    if text.lstrip().startswith("/"):
        return "command"

    media_type, media = select_media(message)

    if not text and not media:
        return "empty"

    sender_name = " ".join(
        str(sender.get(key) or "")
        for key in ("first_name", "last_name")
    ).strip()

    reply_to = (
        message.get("reply_to_message") or {}
    ).get("message_id")

    group_id = message.get("media_group_id")

    # Short timeout: archive problems must not block
    # the normal bot for a long time.
    db = sqlite3.connect(
        f"file:{Path(path).resolve()}?mode=rw",
        uri=True,
        timeout=0.1
    )

    try:
        db.execute("PRAGMA foreign_keys=ON")

        with db:
            db.execute("BEGIN IMMEDIATE")

            permission = db.execute("""
                SELECT allowed
                FROM archive_permissions
                WHERE chat_id=? AND user_id=?
            """, (chat_id, user_id)).fetchone()

            if not permission or permission[0] != 1:
                return "no_permission"

            cursor = db.execute("""
                INSERT OR IGNORE INTO archive_messages
                (
                    chat_id, message_id, timestamp,
                    sender_id, sender_name, text,
                    reply_to, media_group_id, origin
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                chat_id,
                message_id,
                timestamp,
                "user" + str(user_id),
                sender_name,
                text,
                reply_to,
                str(group_id) if group_id else None,
                "telegram_live"
            ))

            inserted = cursor.rowcount == 1

            message_row = db.execute("""
                SELECT row_id FROM archive_messages
                WHERE chat_id=? AND message_id=?
            """, (chat_id, message_id)).fetchone()[0]

            if media and media.get("file_id"):
                size = media.get("file_size")

                too_large = (
                    type(size) is int
                    and size > MAX_FILE_SIZE
                )

                db.execute("""
                    INSERT OR IGNORE INTO archive_download_jobs
                    (
                        message_row, media_type,
                        file_id, file_unique_id,
                        file_size, mime_type,
                        status, created_at, last_error
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    message_row,
                    media_type,
                    media["file_id"],
                    media.get("file_unique_id"),
                    size,
                    media.get("mime_type"),
                    "skipped" if too_large else "pending",
                    int(time.time()),
                    "file_too_large" if too_large else None
                ))

            return "inserted" if inserted else "existing"

    finally:
        db.close()


if __name__ == "__main__":
    initialize_live()
    print("LIVE ARCHIVE SCHEMA: OK")
    print("AUTOMATIC CAPTURE: NOT ENABLED")
