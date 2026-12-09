"""Task-specific Ollama model routing."""

import os

from inference import runner_options


SECONDARY_URL = "http://192.168.1.59:11434"
SECONDARY_MODEL = "qwen3.6:35b-a3b-q4_K_M"

SECONDARY_THREADS = 14
SECONDARY_CONTEXT = 12288


def route_enabled(task):
    return os.environ.get(
        "BUBUS_AI_ROUTE_" + task.upper(),
        "0"
    ).strip().lower() in {"1", "true", "yes", "on"}


def model_candidates(task, config, **sampling):

    primary = {
        "route": "primary",
        "url": config["ollama_url"].rstrip("/"),
        "model": config["model"],
        "keep_alive": "24h",
        "options": runner_options(**sampling),
        "extra": {},
    }

    if not route_enabled(task):
        return [primary]

    if task not in {"factcheck", "article", "summary", "goal_caption", "editorial"}:
        return [primary]

    secondary = {
        "route": "secondary",
        "url": SECONDARY_URL,
        "model": SECONDARY_MODEL,
        "keep_alive": -1,
        "options": dict(
            sampling,
            num_ctx=SECONDARY_CONTEXT,
            num_thread=SECONDARY_THREADS,
        ),
        "extra": {
            "think": False,
        },
    }

    return [secondary, primary]


SUMMARY_THRESHOLD = 6000


def summary_candidates(config, input_chars, **sampling):
    if input_chars < SUMMARY_THRESHOLD:
        return model_candidates("dialogue", config, **sampling)

    return model_candidates("summary", config, **sampling)
