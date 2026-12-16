"""Non-sensitive per-call Ollama telemetry."""

import json
import logging
import os
import sqlite3
import time
import uuid

from pathlib import Path
from inference import generation_stats

LOG = logging.getLogger(__name__)

DB_PATH = (
    Path(__file__).resolve().parent
    / "state"
    / "inference.sqlite3"
)

TASKS = {
    "dialogue",
    "thoughtful",
    "summary",
    "factcheck",
    "article",
    "goal_caption",
    "editorial",
    "vision",
    "vision_answer",
    "activity",
    "prediction",
}

ROUTES = {"primary", "secondary", "vision"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS inference_events (
    cursor_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    created REAL NOT NULL,
    task TEXT NOT NULL,
    route TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL,
    http_code INTEGER,
    error_type TEXT,
    done_reason TEXT,
    threads INTEGER,
    metrics TEXT NOT NULL
)
"""


def enabled():
    return os.environ.get(
        "BUBUS_AI_TELEMETRY", "0"
    ).strip().lower() in {"1", "true", "yes", "on"}


def connect():
    DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
        mode=0o700,
    )

    fd = os.open(
        DB_PATH,
        os.O_CREAT | os.O_RDWR,
        0o600,
    )
    os.close(fd)

    db = sqlite3.connect(DB_PATH, timeout=1)

    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute(SCHEMA)

        db.execute("""
            CREATE INDEX IF NOT EXISTS
            inference_events_created
            ON inference_events(created)
        """)

        return db

    except Exception:
        db.close()
        raise


def record(task, route, payload, result, elapsed,
           error=None, decision=None):

    if not enabled():
        return

    try:
        if task not in TASKS or route not in ROUTES:
            return

        model = payload.get("model", "")

        if (
            not isinstance(model, str)
            or not 1 <= len(model) <= 150
            or not all(
                c.isalnum() or c in ":._/-"
                for c in model
            )
        ):
            return

        options = payload.get("options") or {}

        stats = generation_stats(
            result,
            elapsed,
            options.get("num_ctx"),
        )

        prompt_seconds = stats.get("prompt_seconds", 0)
        if decision in {"short", "full", "context", "logic", "queue", "cooldown",
                        "transport", "overload", "server", "model", "empty", "deadline"}:
            stats["decision"] = decision
        prompt_tokens = stats.get("prompt_tokens")

        if prompt_seconds > 0 and prompt_tokens is not None:
            stats["prompt_tokens_per_second"] = round(
                prompt_tokens / prompt_seconds,
                2,
            )

        status = "response_received"
        reason = None
        error_type = None
        http_code = None

        if error is not None:
            code = getattr(error, "code", None)

            if type(code) is int:
                http_code = code

            error_type = type(error).__name__

            status = (
                "http_error"
                if http_code
                else "transport_or_call_error"
            )

        elif not isinstance(result, dict):
            status = "invalid_response"

        elif result.get("error"):
            status = "model_error"

        elif decision and (not isinstance(result.get("message"), dict)
                           or not isinstance(result["message"].get("content"), str)
                           or not result["message"]["content"].strip()):
            status = "invalid_response"

        else:
            raw_reason = result.get("done_reason")

            if raw_reason in ("stop", "length", "load"):
                reason = raw_reason

            if reason == "length":
                status = "truncated"

        threads = options.get("num_thread")

        if type(threads) is not int:
            threads = None

        db = connect()

        try:
            with db:
                db.execute("""
                    INSERT INTO inference_events (
                        event_id, created, task,
                        route, model, status,
                        http_code, error_type,
                        done_reason, threads, metrics
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                    )
                """, (
                    uuid.uuid4().hex,
                    time.time(),
                    task,
                    route,
                    model,
                    status,
                    http_code,
                    error_type,
                    reason,
                    threads,
                    json.dumps(
                        stats,
                        ensure_ascii=False,
                        allow_nan=False,
                    ),
                ))
        finally:
            db.close()

    except Exception as exc:
        LOG.warning(
            "Inference telemetry skipped: %s",
            type(exc).__name__,
        )


def measured_call(task, route, call, url, payload,
                  *, decision=None, **kwargs):
    from quality_stats import observe
    observe(payload)

    if not enabled():
        return call(url, payload, **kwargs)

    started = time.monotonic()
    result = None
    error = None

    try:
        result = call(url, payload, **kwargs)
        return result

    except Exception as exc:
        error = exc
        raise

    finally:
        record(
            task,
            route,
            payload,
            result,
            time.monotonic() - started,
            error,
            decision,
        )
