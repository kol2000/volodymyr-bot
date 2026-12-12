"""Extractive historical recall without language model inference."""

from datetime import datetime
from zoneinfo import ZoneInfo

from archive_search import search
from media_archive import DATABASE

MOSCOW = ZoneInfo("Europe/Moscow")


def recall(chat_id, user_id, query, path=DATABASE):

    if not query.strip():
        return "Укажи, что искать: /archive_find текст"

    rows = search(
        chat_id,
        user_id,
        query,
        path=path,
        limit=5
    )

    return format_rows(chat_id, rows)


def format_rows(chat_id, rows):
    if not rows:
        return (
            "В доступной истории ничего не найдено. "
            "Возможно, нужных сообщений нет в индексе "
            "или доступ к ним ограничен."
        )

    parts = ["Найдено в архиве переписки:"]

    for row in rows:

        date = datetime.fromtimestamp(
            row["timestamp"], MOSCOW
        ).strftime("%d.%m.%Y %H:%M")

        name = " ".join(
            (row["sender_name"] or "Участник").split()
        )[:80]

        text = row["text"][:350].strip()
        identifier = row["message_id"]

        quote = f"«{text}»" if not row.get("media") else f"Распознавание изображения (ИИ может ошибаться): {text}"
        block = (
            f"{date} — {name}\n"
            f"{quote}"
        )

        if len(row["text"]) > 350:
            block += "…"

        if (
            identifier > 0
            and str(chat_id).startswith("-100")
        ):
            group = str(chat_id)[4:]

            block += (
                f"\nhttps://t.me/c/{group}/{identifier}"
            )

        if len("\n\n".join(parts + [block]).encode("utf-16-le")) > 8192:
            break
        parts.append(block)

    return "\n\n".join(parts)
