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
    "/archive_status",
    "/archive_delete",
    "/archive_delete_confirm"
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


    with closing(connect(path)) as db:
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS archive_delete_requests (
                    chat_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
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
                WHERE allowed != excluded.allowed
            """, (
                chat_id, user_id, int(allowed), now
            ))


def action(command, chat_id, user_id, path=DATABASE):
    if command not in COMMANDS:
        return None

    if command == "/archive_delete":
        return request_deletion(chat_id, user_id, path)

    if command == "/archive_delete_confirm":
        return confirm_deletion(chat_id, user_id, path)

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
        "Поиск по разрешённым записям доступен участникам с включённой историей. "
        "Цитаты видны всей группе. "
        "Обработка выполняется локально.\n"
        "Отключение разрешения не удаляет ранее "
        "сохранённые данные автоматически."
    )


def delete_participant(chat_id, user_id, path=DATABASE):
    """Remove indexed participant data and revoke permissions."""

    validate_identity(chat_id, user_id)

    sender = "user" + str(user_id)
    now = int(time.time())

    with closing(connect(path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")

            for table in (
                "archive_permissions",
                "archive_history_permissions"
            ):
                db.execute(f"""
                    INSERT INTO {table}
                    (chat_id, user_id, allowed, updated_at)
                    VALUES (?, ?, 0, ?)
                    ON CONFLICT(chat_id, user_id)
                    DO UPDATE SET
                        allowed=0,
                        updated_at=excluded.updated_at
                """, (chat_id, user_id, now))

            args = (chat_id, sender)

            db.execute("""
                DELETE FROM archive_descriptions
                WHERE media_id IN (
                    SELECT a.media_id
                    FROM archive_media a
                    JOIN archive_messages m
                        ON m.row_id=a.message_row
                    WHERE m.chat_id=? AND m.sender_id=?
                )
            """, args)

            db.execute("""
                DELETE FROM archive_download_jobs
                WHERE message_row IN (
                    SELECT row_id FROM archive_messages
                    WHERE chat_id=? AND sender_id=?
                )
            """, args)

            media = db.execute("""
                DELETE FROM archive_media
                WHERE message_row IN (
                    SELECT row_id FROM archive_messages
                    WHERE chat_id=? AND sender_id=?
                )
            """, args).rowcount

            messages = db.execute("""
                DELETE FROM archive_messages
                WHERE chat_id=? AND sender_id=?
            """, args).rowcount

    return {
        "messages": messages,
        "media_references": media
    }


def request_deletion(chat_id, user_id, path=DATABASE):
    validate_identity(chat_id, user_id)

    with closing(connect(path)) as db:
        with db:
            db.execute("""
                INSERT INTO archive_delete_requests
                (chat_id, user_id, expires_at)
                VALUES (?, ?, ?)
                ON CONFLICT(chat_id, user_id)
                DO UPDATE SET
                    expires_at=excluded.expires_at
            """, (
                chat_id, user_id,
                int(time.time()) + 300
            ))

    return (
        "Будут удалены ваши записи из мультимедийной "
        "базы Бубуса, результаты распознавания "
        "и задания на загрузку. "
        "Оба разрешения будут отключены. "
        "Исходный экспорт, физические медиафайлы "
        "и другие базы памяти не удаляются.\n\n"
        "Для подтверждения в течение 5 минут:\n"
        "/archive_delete_confirm"
    )


def confirm_deletion(chat_id, user_id, path=DATABASE):
    validate_identity(chat_id, user_id)

    with closing(connect(path)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")

            row = db.execute("""
                SELECT expires_at
                FROM archive_delete_requests
                WHERE chat_id=? AND user_id=?
            """, (chat_id, user_id)).fetchone()

            db.execute("""
                DELETE FROM archive_delete_requests
                WHERE chat_id=? AND user_id=?
            """, (chat_id, user_id))

            if not row or row[0] <= int(time.time()):
                return (
                    "Нет действующего запроса на удаление. "
                    "Используйте /archive_delete."
                )

    result = delete_participant(chat_id, user_id, path)

    return (
        "Записи мультимедийной базы удалены.\n"
        f"Сообщений: {result['messages']}.\n"
        f"Ссылок на медиа: {result['media_references']}.\n"
        "Архивирование отключено.\n"
        "Исходные файлы и другие базы не затронуты."
    )
