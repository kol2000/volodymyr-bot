"""Lightweight Ollama health checks without model generation."""

import time

import json
from urllib.request import Request, urlopen


def get_json(url, timeout=5):
    request = Request(
        url,
        headers={'Accept': 'application/json'},
        method='GET',
    )

    with urlopen(request, timeout=timeout) as response:
        data = response.read(2_000_001)

    if len(data) > 2_000_000:
        raise ValueError('Response too large')

    return json.loads(data)

from model_router import SECONDARY_URL, SECONDARY_MODEL


def check_ollama(base_url, expected_model, expected_context,
                 call=get_json):

    started = time.perf_counter()
    base_url = base_url.rstrip('/')

    def finish(status, detail, **extra):
        return {
            'status': status,
            'detail': detail,
            'checked': time.time(),
            'response_ms': round(
                (time.perf_counter() - started) * 1000, 1
            ),
            'model': expected_model,
            **extra,
        }

    try:
        version = call(
            base_url + '/api/version',
            timeout=5,
        )

        tags = call(
            base_url + '/api/tags',
            timeout=5,
        )

        running = call(
            base_url + '/api/ps',
            timeout=5,
        )

        if (
            not isinstance(version, dict)
            or not version.get('version')
            or not isinstance(tags, dict)
            or not isinstance(tags.get('models'), list)
            or not isinstance(running, dict)
            or not isinstance(running.get('models'), list)
        ):
            return finish('error', 'Некорректный ответ Ollama API')

        installed = next(
            (
                model for model in tags['models']
                if model.get('name') == expected_model
            ),
            None,
        )

        loaded = next(
            (
                model for model in running['models']
                if model.get('name') == expected_model
            ),
            None,
        )

        if installed is None:
            return finish(
                'error',
                'Необходимая модель не установлена',
                installed=False,
                loaded=False,
            )

        if loaded is None:
            return finish(
                'warn',
                'Модель установлена, но не загружена в память',
                installed=True,
                loaded=False,
            )

        context = loaded.get('context_length')
        memory_gib = round(
            loaded.get('size', 0) / 1024**3, 2
        )

        extra = {
            'installed': True,
            'loaded': True,
            'context': context,
            'memory_gib': memory_gib,
            'expected_context': expected_context,
            'ollama_version': version['version'],
        }

        detail = (
            f"Ollama {version['version']}; "
            f"модель в RAM {memory_gib:.2f} ГиБ; "
            f"контекст {context}/{expected_context}"
        )

        if context != expected_context:
            return finish(
                'warn',
                detail + '; неверный контекст',
                **extra,
            )

        return finish('ok', detail, **extra)

    except Exception as error:
        return finish(
            'error',
            'Ollama недоступна или проверка не выполнена: '
            + type(error).__name__,
        )


def primary_health(config):
    return check_ollama(
        config['ollama_url'],
        config['model'],
        12288,
    )


def secondary_health():
    return check_ollama(
        SECONDARY_URL,
        SECONDARY_MODEL,
        12288,
    )


def vision_health(config):
    endpoint = config.get('vision_url') or config['ollama_url']

    if endpoint.endswith('/api/chat'):
        endpoint = endpoint[:-len('/api/chat')]

    return check_ollama(
        endpoint,
        config.get('vision_model', 'gemma3:4b'),
        4096,
    )
