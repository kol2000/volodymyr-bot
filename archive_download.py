"""Bounded local download worker for Telegram archive."""

import hashlib
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
import urllib.request

from pathlib import Path

from media_archive import ARCHIVE, DATABASE
from archive_live import MAX_FILE_SIZE

LOG = logging.getLogger("volodymyryr.archive")

MIN_FREE = 20 * 1024**3
MAX_ATTEMPTS = 5


class PermanentError(Exception):
    pass


class NoSpace(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise PermanentError("unexpected_redirect")


def download(telegram, file_id):
    info = telegram.call("getFile", file_id=file_id)

    path = info.get("file_path", "")
    size = info.get("file_size")

    if type(size) is int and size > MAX_FILE_SIZE:
        raise PermanentError("file_too_large")

    if (
        not re.fullmatch(r"[A-Za-z0-9_./-]+", path)
        or path.startswith("/")
        or ".." in path.split("/")
    ):
        raise PermanentError("invalid_file_path")

    base = telegram.base

    if not re.fullmatch(
        r"https://api\.telegram\.org/bot[0-9]+:[A-Za-z0-9_-]+/",
        base
    ):
        raise PermanentError("invalid_endpoint")

    url = base.replace(
        "https://api.telegram.org/bot",
        "https://api.telegram.org/file/bot",
        1
    ) + path

    opener = urllib.request.build_opener(NoRedirect())

    with opener.open(url, timeout=20) as response:
        data = response.read(MAX_FILE_SIZE + 1)

    if len(data) > MAX_FILE_SIZE:
        raise PermanentError("file_too_large")

    if not data:
        raise ValueError("empty_file")

    if type(size) is int and len(data) != size:
        raise ValueError("incomplete_file")

    return data


def open_db(path):
    db = sqlite3.connect(path, timeout=2)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def permitted(db, job_id):
    return db.execute("""
        SELECT j.*
        FROM archive_download_jobs j
        JOIN archive_messages m
          ON m.row_id=j.message_row
        JOIN archive_permissions p
          ON p.chat_id=m.chat_id
         AND m.sender_id='user' || p.user_id
        WHERE j.job_id=?
          AND j.status='pending'
          AND p.allowed=1
    """, (job_id,)).fetchone()


def process_one(
    telegram,
    path=DATABASE,
    archive=ARCHIVE,
    downloader=download,
    min_free=MIN_FREE
):
    archive = Path(archive).resolve()
    media_root = archive / "media"

    media_root.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700
    )

    if shutil.disk_usage(media_root).free < min_free + MAX_FILE_SIZE:
        return "low_disk_space"

    db = open_db(path)

    try:
        job = db.execute("""
            SELECT j.*
            FROM archive_download_jobs j
            JOIN archive_messages m
              ON m.row_id=j.message_row
            JOIN archive_permissions p
              ON p.chat_id=m.chat_id
             AND m.sender_id='user' || p.user_id
            WHERE j.status='pending'
              AND j.retry_after<=?
              AND p.allowed=1
            ORDER BY j.created_at, j.job_id
            LIMIT 1
        """, (int(time.time()),)).fetchone()

        if not job:
            return "idle"

        job_id = job["job_id"]

        try:
            data = downloader(telegram, job["file_id"])

            if not isinstance(data, bytes) or not data:
                raise ValueError("invalid_file_data")

            if len(data) > MAX_FILE_SIZE:
                raise PermanentError("file_too_large")

            if (
                shutil.disk_usage(media_root).free
                < min_free + len(data)
            ):
                raise NoSpace()

            digest = hashlib.sha256(data).hexdigest()

            folder = media_root / digest[:2]
            folder.mkdir(exist_ok=True, mode=0o700)

            destination = folder / digest

            relative = str(
                destination.relative_to(archive)
            )

            with db:
                db.execute("BEGIN IMMEDIATE")

                # Recheck permission after downloading.
                if not permitted(db, job_id):
                    return "permission_revoked"

                if destination.exists():
                    if (
                        destination.is_symlink()
                        or not destination.is_file()
                        or hashlib.sha256(
                            destination.read_bytes()
                        ).hexdigest() != digest
                    ):
                        raise PermanentError("invalid_existing_file")
                else:
                    fd, temporary = tempfile.mkstemp(
                        dir=folder,
                        prefix=".download-"
                    )

                    try:
                        with os.fdopen(fd, "wb") as file:
                            file.write(data)
                            file.flush()
                            os.fsync(file.fileno())

                        os.replace(temporary, destination)

                    finally:
                        if os.path.exists(temporary):
                            os.unlink(temporary)

                db.execute("""
                    INSERT OR IGNORE INTO archive_media
                    (
                        message_row, media_type,
                        relative_path, file_unique_id,
                        sha256, size_bytes, mime_type,
                        availability
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'available')
                """, (
                    job["message_row"],
                    job["media_type"],
                    relative,
                    job["file_unique_id"],
                    digest,
                    len(data),
                    job["mime_type"]
                ))

                db.execute("""
                    UPDATE archive_download_jobs
                    SET status='completed',
                        attempts=attempts+1,
                        last_error=NULL
                    WHERE job_id=?
                """, (job_id,))

            return "completed"

        except NoSpace:
            return "low_disk_space"

        except Exception as error:

            attempts = job["attempts"] + 1

            permanent = isinstance(error, PermanentError)

            status = (
                "failed"
                if permanent or attempts >= MAX_ATTEMPTS
                else "pending"
            )

            delay = min(
                3600,
                60 * 2**min(attempts-1, 6)
            )

            with db:
                db.execute("""
                    UPDATE archive_download_jobs
                    SET attempts=?, status=?,
                        retry_after=?, last_error=?
                    WHERE job_id=?
                      AND status='pending'
                """, (
                    attempts,
                    status,
                    int(time.time()) + delay,
                    type(error).__name__,
                    job_id
                ))

            return "failed" if status == "failed" else "retry"

    finally:
        db.close()


def worker(telegram, path=DATABASE, archive=ARCHIVE):
    """Run only one download worker per archive."""

    import fcntl

    lock_path = Path(archive) / "download.lock"

    fd = os.open(
        lock_path, os.O_CREAT | os.O_RDWR, 0o600
    )

    try:
        try:
            fcntl.flock(
                fd,
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError:
            return

        LOG.info("Archive download worker started")

        while True:
            try:
                result = process_one(
                    telegram, path, archive
                )

                if result == "idle":
                    time.sleep(5)

                elif result == "low_disk_space":
                    LOG.warning(
                        "Archive download paused: low disk space"
                    )
                    time.sleep(300)

                else:
                    time.sleep(2)

            except Exception as error:
                LOG.warning(
                    "Archive worker error: %s",
                    type(error).__name__
                )
                time.sleep(30)

    finally:
        os.close(fd)
