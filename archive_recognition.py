"""Persistent recognition queue for the local media archive."""

import time
import uuid

from contextlib import closing

from media_archive import DATABASE, connect
from archive_privacy import initialize_privacy

MAX_ATTEMPTS = 3
LEASE_SECONDS = 900

SUPPORTED = (
    "photo",
    "sticker",
    "animation"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS archive_recognition_jobs (
    media_id INTEGER PRIMARY KEY
        REFERENCES archive_media(media_id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_token TEXT,
    lease_until INTEGER NOT NULL DEFAULT 0,
    retry_after INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);

CREATE INDEX IF NOT EXISTS archive_recognition_pending
ON archive_recognition_jobs(status, retry_after, lease_until);

CREATE VIRTUAL TABLE IF NOT EXISTS archive_visual_fts USING fts5(
    recognized_text, description, content='archive_descriptions', content_rowid='media_id'
);
CREATE TRIGGER IF NOT EXISTS archive_visual_insert AFTER INSERT ON archive_descriptions BEGIN
    INSERT INTO archive_visual_fts(rowid, recognized_text, description)
    VALUES (new.media_id, new.recognized_text, new.description);
END;
CREATE TRIGGER IF NOT EXISTS archive_visual_delete AFTER DELETE ON archive_descriptions BEGIN
    INSERT INTO archive_visual_fts(archive_visual_fts,rowid,recognized_text,description)
    VALUES ('delete',old.media_id,old.recognized_text,old.description);
END;
CREATE TRIGGER IF NOT EXISTS archive_visual_update AFTER UPDATE ON archive_descriptions BEGIN
    INSERT INTO archive_visual_fts(archive_visual_fts,rowid,recognized_text,description)
    VALUES ('delete',old.media_id,old.recognized_text,old.description);
    INSERT INTO archive_visual_fts(rowid, recognized_text, description)
    VALUES (new.media_id, new.recognized_text, new.description);
END;
"""

PERMITTED = """
(
    m.origin = 'telegram_live'
    AND EXISTS (
        SELECT 1 FROM archive_permissions p
        WHERE p.chat_id = m.chat_id
          AND m.sender_id = 'user' || p.user_id
          AND p.allowed = 1
    )
)
OR
(
    m.origin = 'telegram_export'
    AND EXISTS (
        SELECT 1 FROM archive_history_permissions p
        WHERE p.chat_id = m.chat_id
          AND m.sender_id = 'user' || p.user_id
          AND p.allowed = 1
    )
)
"""


def initialize_recognition(path=DATABASE):
    initialize_privacy(path)

    with closing(connect(path)) as db:
        with db:
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
            if not db.execute("PRAGMA user_version").fetchone()[0]:
                db.execute("INSERT INTO archive_visual_fts(archive_visual_fts) VALUES('rebuild')")
                db.execute("PRAGMA user_version=1")


def enqueue(chat_id, path=DATABASE):
    marks = ",".join("?" for _ in SUPPORTED)

    with closing(connect(path)) as db:
        with db:
            cursor = db.execute(f"""
                INSERT OR IGNORE INTO
                    archive_recognition_jobs(media_id)
                SELECT a.media_id
                FROM archive_media a
                JOIN archive_messages m
                  ON m.row_id = a.message_row
                WHERE m.chat_id = ?
                  AND a.availability = 'available'
                  AND a.relative_path IS NOT NULL
                  AND a.media_type IN ({marks})
                  AND ({PERMITTED})
                  AND NOT EXISTS (
                      SELECT 1
                      FROM archive_descriptions d
                      WHERE d.media_id = a.media_id
                        AND d.status = 'done'
                  )
            """, (chat_id, *SUPPORTED))

            return cursor.rowcount


def claim(chat_id, path=DATABASE, now=None,
          media_types=None):
    media_types = tuple(
        SUPPORTED if media_types is None else media_types
    )

    if not media_types:
        return None

    if any(kind not in SUPPORTED for kind in media_types):
        raise ValueError("Unsupported media type")

    marks = ",".join("?" for _ in media_types)

    now = int(time.time() if now is None else now)

    with closing(connect(path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")

            db.execute("""
                UPDATE archive_recognition_jobs
                SET status='failed',
                    lease_token=NULL,
                    last_error='lease_expired'
                WHERE status='processing'
                  AND lease_until <= ?
                  AND attempts >= ?
            """, (now, MAX_ATTEMPTS))

            row = db.execute(f"""
                SELECT
                    j.media_id,
                    a.relative_path,
                    a.media_type,
                    a.mime_type,
                    m.message_id,
                    m.timestamp
                FROM archive_recognition_jobs j
                JOIN archive_media a
                  ON a.media_id = j.media_id
                JOIN archive_messages m
                  ON m.row_id = a.message_row
                WHERE m.chat_id = ?
                  AND a.availability = 'available'
                  AND ({PERMITTED})
                  AND a.media_type IN ({marks})
                  AND j.attempts < ?
                  AND (
                      (j.status='pending'
                       AND j.retry_after <= ?)
                      OR
                      (j.status='processing'
                       AND j.lease_until <= ?)
                  )
                ORDER BY
                    CASE WHEN m.origin='telegram_live'
                         THEN 0 ELSE 1 END,
                    m.timestamp DESC,
                    j.media_id DESC
                LIMIT 1
            """, (chat_id, *media_types, MAX_ATTEMPTS, now, now)).fetchone()

            if not row:
                return None

            token = uuid.uuid4().hex

            db.execute("""
                UPDATE archive_recognition_jobs
                SET status='processing',
                    attempts=attempts+1,
                    lease_token=?,
                    lease_until=?
                WHERE media_id=?
            """, (
                token, now + LEASE_SECONDS, row[0]
            ))

            return {
                "media_id": row[0],
                "relative_path": row[1],
                "media_type": row[2],
                "mime_type": row[3],
                "message_id": row[4],
                "timestamp": row[5],
                "token": token,
                "chat_id": chat_id
            }


def complete(job, result, path=DATABASE):
    now = int(time.time())

    with closing(connect(path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")

            row = db.execute(f"""
                SELECT j.media_id
                FROM archive_recognition_jobs j
                JOIN archive_media a
                  ON a.media_id = j.media_id
                JOIN archive_messages m
                  ON m.row_id = a.message_row
                WHERE j.media_id=?
                  AND j.lease_token=?
                  AND j.status='processing'
                  AND j.lease_until>?
                  AND m.chat_id=?
                  AND ({PERMITTED})
            """, (
                job["media_id"],
                job["token"],
                now,
                job["chat_id"]
            )).fetchone()

            if not row:
                return False

            db.execute("""
                INSERT INTO archive_descriptions (
                    media_id, model, description,
                    recognized_text, transcript,
                    status, processed_at
                )
                VALUES (?, ?, ?, ?, ?, 'done', ?)
                ON CONFLICT(media_id) DO UPDATE SET
                    model=excluded.model,
                    description=excluded.description,
                    recognized_text=excluded.recognized_text,
                    transcript=excluded.transcript,
                    status='done',
                    processed_at=excluded.processed_at
            """, (
                job["media_id"],
                str(result.get("model", ""))[:200],
                str(result.get("description", ""))[:12000],
                str(result.get("recognized_text", ""))[:30000],
                str(result.get("transcript", ""))[:100000],
                now
            ))

            db.execute("""
                UPDATE archive_recognition_jobs
                SET status='done',
                    lease_token=NULL,
                    lease_until=0,
                    last_error=NULL
                WHERE media_id=?
            """, (job["media_id"],))

            return True


def fail(job, error, path=DATABASE):
    with closing(connect(path)) as db:
        with db:
            cursor = db.execute("""
                UPDATE archive_recognition_jobs
                SET status=CASE
                    WHEN attempts>=? THEN 'failed'
                    ELSE 'pending' END,
                    lease_token=NULL,
                    lease_until=0,
                    retry_after=?,
                    last_error=?
                WHERE media_id=?
                  AND status='processing'
                  AND lease_token=?
            """, (
                MAX_ATTEMPTS,
                int(time.time()) + 300,
                type(error).__name__,
                job["media_id"],
                job["token"]
            ))

            return cursor.rowcount == 1


def authorized(job, path=DATABASE):
    """Check current permission and recognition lease."""

    with closing(connect(path)) as db:

        row = db.execute(f"""
            SELECT 1
            FROM archive_recognition_jobs j
            JOIN archive_media a
              ON a.media_id = j.media_id
            JOIN archive_messages m
              ON m.row_id = a.message_row
            WHERE j.media_id = ?
              AND j.lease_token = ?
              AND j.status = 'processing'
              AND j.lease_until > ?
              AND m.chat_id = ?
              AND a.relative_path = ?
              AND a.availability = 'available'
              AND ({PERMITTED})
        """, (
            job["media_id"],
            job["token"],
            int(time.time()),
            job["chat_id"],
            job["relative_path"]
        )).fetchone()

        return row is not None
