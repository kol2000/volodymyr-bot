"""Local multimodal Telegram archive."""

import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "state/media_archive"
DATABASE = ARCHIVE / "database/archive.sqlite3"

SCHEMA = """
CREATE TABLE IF NOT EXISTS archive_messages (
    row_id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    timestamp INTEGER NOT NULL,
    sender_id TEXT,
    sender_name TEXT,
    message_type TEXT NOT NULL DEFAULT 'message',
    text TEXT NOT NULL DEFAULT '',
    reply_to INTEGER,
    media_group_id TEXT,
    origin TEXT NOT NULL,
    UNIQUE(chat_id, message_id)
);

CREATE TABLE IF NOT EXISTS archive_media (
    media_id INTEGER PRIMARY KEY,
    message_row INTEGER NOT NULL
        REFERENCES archive_messages(row_id),
    media_type TEXT NOT NULL,
    relative_path TEXT,
    file_unique_id TEXT,
    sha256 TEXT,
    size_bytes INTEGER,
    mime_type TEXT,
    availability TEXT NOT NULL DEFAULT 'pending',
    UNIQUE(message_row, media_type, relative_path)
);

CREATE TABLE IF NOT EXISTS archive_descriptions (
    media_id INTEGER PRIMARY KEY
        REFERENCES archive_media(media_id),
    model TEXT,
    description TEXT,
    recognized_text TEXT,
    transcript TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    processed_at INTEGER
);

CREATE TABLE IF NOT EXISTS archive_imports (
    import_id INTEGER PRIMARY KEY,
    source_path TEXT NOT NULL,
    chat_id INTEGER,
    started_at INTEGER NOT NULL,
    finished_at INTEGER,
    imported INTEGER NOT NULL DEFAULT 0,
    skipped INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'running'
);

CREATE INDEX IF NOT EXISTS archive_messages_time
ON archive_messages(chat_id, timestamp);

CREATE INDEX IF NOT EXISTS archive_messages_sender
ON archive_messages(chat_id, sender_id, timestamp);

CREATE INDEX IF NOT EXISTS archive_messages_reply
ON archive_messages(chat_id, reply_to);

CREATE INDEX IF NOT EXISTS archive_media_hash
ON archive_media(sha256);

CREATE INDEX IF NOT EXISTS archive_media_status
ON archive_media(availability);

CREATE VIRTUAL TABLE IF NOT EXISTS archive_fts USING fts5(
    text,
    sender_name,
    content='archive_messages',
    content_rowid='row_id',
    tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS archive_fts_insert
AFTER INSERT ON archive_messages BEGIN
    INSERT INTO archive_fts(rowid, text, sender_name)
    VALUES (new.row_id, new.text, new.sender_name);
END;

CREATE TRIGGER IF NOT EXISTS archive_fts_delete
AFTER DELETE ON archive_messages BEGIN
    INSERT INTO archive_fts(
        archive_fts, rowid, text, sender_name
    )
    VALUES (
        'delete', old.row_id, old.text, old.sender_name
    );
END;

CREATE TRIGGER IF NOT EXISTS archive_fts_update
AFTER UPDATE ON archive_messages BEGIN
    INSERT INTO archive_fts(
        archive_fts, rowid, text, sender_name
    )
    VALUES (
        'delete', old.row_id, old.text, old.sender_name
    );

    INSERT INTO archive_fts(rowid, text, sender_name)
    VALUES (new.row_id, new.text, new.sender_name);
END;
"""


def connect(path=DATABASE):
    path = Path(path)

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700
    )

    # Closing another fd for an existing SQLite file drops process-wide
    # POSIX locks, allowing another process to unlink the active WAL.
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    except FileExistsError:
        pass
    else:
        os.close(fd)

    db = sqlite3.connect(path, timeout=30)

    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")

    return db


def initialize(path=DATABASE):
    db = connect(path)

    try:
        db.executescript(SCHEMA)
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    initialize()
    print("ARCHIVE DATABASE:", DATABASE)
    print("INITIALIZATION: OK")
