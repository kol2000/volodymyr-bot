"""Streaming Telegram Desktop export reader."""

import json
from pathlib import Path
import ijson


def flatten_text(value):
    if isinstance(value, str):
        return value

    if isinstance(value, list):
        return "".join(
            flatten_text(item) for item in value
        )

    if isinstance(value, dict):
        return flatten_text(value.get("text", ""))

    return ""


def read_header(path):
    header = {}

    with open(path, "rb") as source:
        for prefix, event, value in ijson.parse(source):

            if prefix == "messages" and event == "start_array":
                return header

            if (
                prefix in ("name", "type", "id")
                and event in ("string", "number")
            ):
                header[prefix] = value

    raise ValueError("Messages array not found")


def iter_messages(path):
    with open(path, "rb") as source:
        yield from ijson.items(source, "messages.item")


def normalize_message(row):
    message_id = row.get("id")

    if (
        type(message_id) is not int
        or message_id == 0
        or not -(2**63) <= message_id < 2**63
    ):
        raise ValueError("Invalid message ID")

    timestamp = int(row["date_unixtime"])

    if timestamp <= 0:
        raise ValueError("Invalid message timestamp")

    sender_id = row.get("from_id") or row.get("actor_id")
    sender_name = row.get("from") or row.get("actor")

    return {
        "message_id": message_id,
        "timestamp": timestamp,
        "sender_id": sender_id,
        "sender_name": sender_name,
        "message_type": row.get("type", "message"),
        "text": flatten_text(row.get("text", "")),
        "reply_to": row.get("reply_to_message_id"),
        "media_group_id": (
            str(row["media_group_id"])
            if row.get("media_group_id") is not None
            else None
        ),
        "origin": "telegram_export"
    }


def media_references(row):
    result = []

    for key in ("photo", "file", "thumbnail"):
        value = row.get(key)

        if not isinstance(value, str) or not value:
            continue

        media_type = {
            "photo": "photo",
            "thumbnail": "thumbnail",
            "file": row.get("media_type") or "document"
        }[key]

        result.append({
            "media_type": media_type,
            "original_path": value,
            "mime_type": (
                row.get("mime_type")
                if key == "file"
                else None
            )
        })

    return result


def resolve_media(export_directory, value):
    root = Path(export_directory).resolve()

    if not value or value.startswith("("):
        return None, "unavailable"

    relative = Path(value)

    if (
        relative.is_absolute()
        or ".." in relative.parts
        or "\\" in value
        or "\x00" in value
    ):
        return None, "invalid_path"

    candidate = (root / relative).resolve()

    if not candidate.is_relative_to(root):
        return None, "invalid_path"

    if not candidate.is_file():
        return None, "missing"

    return candidate, "available"
