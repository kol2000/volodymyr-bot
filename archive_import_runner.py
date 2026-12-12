"""Resumable, local Telegram history import."""

import argparse
import re
from archive_privacy import initialize_privacy
import json
import sqlite3
import time
from pathlib import Path
from collections import Counter

from media_archive import (
    ARCHIVE, DATABASE, initialize, connect
)

from telegram_archive_import import (
    read_header,
    iter_messages,
    normalize_message,
    media_references,
    resolve_media
)

BATCH_SIZE = 2000

def verify_chat(header, chat_id):
    export_id = int(header["id"])
    kind = header.get("type")

    if kind in (
        "private_supergroup",
        "public_supergroup"
    ):
        expected = -(10**12 + export_id)

    elif kind == "private_group":
        expected = -export_id

    else:
        raise ValueError("Unsupported export chat type")

    if expected != chat_id:
        raise ValueError("Export chat identity mismatch")

def bound_chat():
    path = ARCHIVE.parent / "bot.sqlite3"

    db = sqlite3.connect(
        f"file:{path}?mode=ro", uri=True
    )

    try:
        row = db.execute(
            "SELECT value FROM settings WHERE key='chat_id'"
        ).fetchone()

        if not row:
            raise ValueError("Bot group is not configured")

        chat_id = json.loads(row[0])

        if type(chat_id) is not int or chat_id >= 0:
            raise ValueError("Invalid configured group")

        return chat_id

    finally:
        db.close()

def import_row(db, chat_id, row, root, archive):
    msg = normalize_message(row)

    sender = msg.get("sender_id")

    if (
        msg.get("message_type") != "message"
        or not isinstance(sender, str)
        or not re.fullmatch(r"user[1-9][0-9]{0,18}", sender)
        or int(sender[4:]) > 9223372036854775807
    ):
        return Counter(skipped_identity=1)

    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")

    allowed = db.execute(
        '''
        SELECT allowed
        FROM archive_history_permissions
        WHERE chat_id=? AND user_id=?
        ''',
        (chat_id, int(sender[4:]))
    ).fetchone()

    if not allowed or allowed[0] != 1:
        return Counter(skipped_permission=1)

    cursor = db.execute("""
        INSERT OR IGNORE INTO archive_messages
        (
            chat_id, message_id, timestamp,
            sender_id, sender_name, message_type,
            text, reply_to, media_group_id, origin
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        chat_id,
        msg["message_id"],
        msg["timestamp"],
        msg["sender_id"],
        msg["sender_name"],
        msg["message_type"],
        msg["text"],
        msg["reply_to"],
        msg["media_group_id"],
        msg["origin"]
    ))

    inserted = cursor.rowcount == 1

    message_row = db.execute("""
        SELECT row_id, origin, sender_id FROM archive_messages
        WHERE chat_id=? AND message_id=?
    """, (
        chat_id, msg["message_id"]
    )).fetchone()
    if message_row[1:] != ("telegram_export", sender):
        return Counter(existing=1)
    message_row = message_row[0]

    stats = Counter()

    stats["inserted" if inserted else "existing"] += 1

    for media in media_references(row):

        path, status = resolve_media(
            root, media["original_path"]
        )

        relative = None
        size = None

        # Preserve a safe expected path even if the
        # corresponding media has not arrived yet.
        if status == "missing":
            expected = (
                root / media["original_path"]
            ).resolve()

            if not expected.is_relative_to(archive):
                raise ValueError("Media outside archive")

            relative = str(expected.relative_to(archive))

        if path is not None:

            if not path.is_relative_to(archive):
                raise ValueError("Media outside archive")

            relative = str(path.relative_to(archive))
            size = path.stat().st_size

        existing = db.execute("""
            SELECT media_id
            FROM archive_media
            WHERE message_row=?
              AND media_type=?
              AND relative_path IS ?
        """, (
            message_row,
            media["media_type"],
            relative
        )).fetchone()

        if existing:
            db.execute("""
                UPDATE archive_media
                SET availability=?,
                    size_bytes=?
                WHERE media_id=?
            """, (
                status, size, existing[0]
            ))
        else:
            db.execute("""
                INSERT INTO archive_media
                (
                    message_row, media_type,
                    relative_path, size_bytes,
                    mime_type, availability
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                message_row,
                media["media_type"],
                relative,
                size,
                media["mime_type"],
                status
            ))

        stats["media_" + status] += 1

    return stats

def run_import(
    path,
    chat_id,
    database=DATABASE,
    archive=ARCHIVE,
    apply=False
):
    path = Path(path).resolve()
    archive = Path(archive).resolve()

    if not path.is_relative_to(archive / "import"):
        raise ValueError("Export must be inside archive/import")

    if not path.is_file():
        raise ValueError("Export file does not exist")

    header = read_header(path)
    verify_chat(header, chat_id)

    print("CHAT ID: VERIFIED", flush=True)
    print("EXPORT TYPE:", header["type"], flush=True)
    print("MODE:", "IMPORT" if apply else "DRY RUN", flush=True)

    stats = Counter()
    committed = Counter()
    started = time.monotonic()

    db = None
    import_id = None

    try:
        if apply:
            initialize_privacy(database)
            db = connect(database)

            import_id = db.execute("""
                INSERT INTO archive_imports
                (source_path, chat_id, started_at)
                VALUES (?, ?, ?)
            """, (
                str(path.relative_to(archive)),
                chat_id,
                int(time.time())
            )).lastrowid

            db.commit()

        for row in iter_messages(path):

            if apply:
                stats.update(import_row(
                    db, chat_id, row,
                    path.parent, archive
                ))
            else:
                normalize_message(row)

                for media in media_references(row):
                    _, status = resolve_media(
                        path.parent,
                        media["original_path"]
                    )
                    stats["media_" + status] += 1

            stats["processed"] += 1

            if stats["processed"] % BATCH_SIZE == 0:

                if db:
                    db.execute("""
                        UPDATE archive_imports
                        SET imported=?, skipped=?
                        WHERE import_id=?
                    """, (
                        stats["inserted"],
                        stats["existing"] + stats["skipped_permission"] + stats["skipped_identity"],
                        import_id
                    ))

                    db.commit()
                    committed = stats.copy()

            if stats["processed"] % 10000 == 0:
                elapsed = time.monotonic() - started

                print(
                    "PROCESSED:", stats["processed"],
                    "| INSERTED:", stats["inserted"],
                    "| EXISTING:", stats["existing"] + stats["skipped_permission"] + stats["skipped_identity"],
                    "| MSG/SEC:",
                    round(stats["processed"] / max(elapsed, .001)),
                    flush=True
                )

        if db:
            db.execute("""
                UPDATE archive_imports
                SET imported=?, skipped=?,
                    finished_at=?, status='completed'
                WHERE import_id=?
            """, (
                stats["inserted"],
                stats["existing"] + stats["skipped_permission"] + stats["skipped_identity"],
                int(time.time()),
                import_id
            ))

            db.commit()

    except BaseException:

        if db:
            db.rollback()

            if import_id is not None:
                db.execute("""
                    UPDATE archive_imports
                    SET imported=?, skipped=?,
                        finished_at=?, status='interrupted'
                    WHERE import_id=?
                """, (
                    committed["inserted"],
                    committed["existing"] + committed["skipped_permission"] + committed["skipped_identity"],
                    int(time.time()),
                    import_id
                ))

                db.commit()

        raise

    finally:
        if db:
            db.close()

    print("\n=== IMPORT RESULT ===")

    for key, value in sorted(stats.items()):
        print(key.upper() + ":", value)

    print(
        "ELAPSED:",
        round(time.monotonic() - started, 2),
        "seconds"
    )

    return stats

if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument("export")
    parser.add_argument("--expected-chat", type=int)
    parser.add_argument(
        "--apply",
        action="store_true"
    )

    args = parser.parse_args()

    chat_id = bound_chat()
    if args.expected_chat is not None and chat_id != args.expected_chat:
        raise ValueError("Bound group changed")
    run_import(
        args.export,
        chat_id,
        apply=args.apply
    )
