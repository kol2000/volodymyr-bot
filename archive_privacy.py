"""Per-participant permissions for the multimodal archive."""

import time

from contextlib import closing

from media_archive import DATABASE, connect
from archive_live import initialize_live

COMMANDS = {
    "/archive_on",
    "/archive_off",
    "/archive_history_on",
    "/archive_history_off",
    "/archive_status"
}


def initialize_privacy(path=DATABASE):
    initialize_live(path)

    with closing(connect(path)) as db:
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS archive_history_permissions (
                    chat_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    allowed INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY(chat_id, user_id)
                )
            """)


def validate_identity(chat_id, user_id):
    if (
        type(chat_id) is not int
        or chat_id >= 0
        or type(user_id) is not int
        or user_id <= 0
    ):
        raise ValueError("Invalid archive identity")


def permissions(chat_id, user_id, path=DATABASE):
    validate_identity(chat_id, user_id)

    with closing(connect(path)) as db:
        result = {}

        for key, table in (
            ("live", "archive_permissions"),
            ("history", "archive_history_permissions")
        ):
            row = db.execute(
                f"SELECT allowed FROM {table} "
                "WHERE chat_id=? AND user_id=?",
                (chat_id, user_id)
            ).fetchone()

            result[key] = bool(row and row[0] == 1)

        return result


def set_permission(chat_id, user_id, scope, allowed,
                   path=DATABASE, now=None):

    validate_identity(chat_id, user_id)

    tables = {
        "live": "archive_permissions",
        "history": "archive_history_permissions"
    }

    if scope not in tables:
        raise ValueError("Invalid permission scope")

    if type(allowed) is not bool:
        raise ValueError("Invalid permission value")

    table = tables[scope]
    now = int(time.time() if now is None else now)

    with closing(connect(path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")

            db.execute(f"""
                INSERT INTO {table}
                (chat_id, user_id, allowed, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id, user_id)
                DO UPDATE SET
                    allowed=excluded.allowed,
                    updated_at=excluded.updated_at
            """, (
                chat_id, user_id, int(allowed), now
            ))


def action(command, chat_id, user_id, path=DATABASE):
    if command not in COMMANDS:
        return None

    operations = {
        "/archive_on": ("live", True),
        "/archive_off": ("live", False),
        "/archive_history_on": ("history", True),
        "/archive_history_off": ("history", False)
    }

    if command in operations:
        scope, allowed = operations[command]

        set_permission(
            chat_id, user_id, scope, allowed, path
        )

    state = permissions(chat_id, user_id, path)

    live = "разрешено" if state["live"] else "запрещено"
    history = (
        "разрешено" if state["history"] else "запрещено"
    )

    return (
        "Настройки долговременной памяти:\n\n"
        f"Новые сообщения: {live}.\n"
        f"Исторические сообщения: {history}.\n\n"
        "Разрешения относятся только к вашим данным. "
        "Обработка выполняется локально.\n"
        "Отключение разрешения не удаляет ранее "
        "сохранённые данные автоматически."
    )
