"""Bounded text-only routing. No network probes and no message storage."""
import logging
import re
import time

from common import APIError
import persona
from conversation import CALL
from inference import record_generation
from inference_telemetry import measured_call
from model_router import SECONDARY_MODEL, SECONDARY_URL, SECONDARY_THREADS, SECONDARY_CONTEXT


SHORT_PROMPT = 'Ты Бубус. Ответь по-русски одной живой репликой до 15 слов. Подхвати шутку или ответь по смыслу. Лёгкая ирония без случайных оскорблений. Не придумывай факты и личные воспоминания. Без разметки.'
SHORT = re.compile(
    r'(?:как (?:у тебя )?(?:дела|жизнь|настроение|сам)|чем занимаешься|что делаешь|'
    r'ну ты и хитрец|как поживаешь|шо делаешь|ты тут|'
    r'(?:пошути|расскажи шутку|придумай шутку)(?: про [а-яё-]{2,20})?)[!?. ]*', re.I)
LOGIC = re.compile(r'\b(?:реши|вычисли|докажи|обоснуй|задач[ау]|сравни|разбери|'
                   r'объясни|рассчитай|посчитай|если\b.+\bто)\b', re.I)


def complexity(job):
    if any(job.get(key) for key in ('dialogue_id', 'quoted_message', 'request_updates',
                                    'response_control', 'detailed', '_revision', 'is_reply')):
        return 'context'
    body = CALL.sub('', job.get('text', '').strip())
    if LOGIC.search(body) or re.search(r'\d\s*[-+*/×÷]\s*\d', body):
        return 'logic'
    return 'short' if SHORT.fullmatch(body) else 'full'


def secondary_payload(payload):
    return dict(payload, model=SECONDARY_MODEL, think=False, keep_alive=-1,
                options=dict(payload['options'], num_thread=SECONDARY_THREADS, num_ctx=SECONDARY_CONTEXT))


class DialogueRouter:
    """One dialogue worker owns this state. Cooldowns expire without health probes."""
    def __init__(self):
        self.until = {}

    def run(self, bot, job, task, payload, timeout, call):
        now = time.monotonic()
        deadline = job.setdefault('_model_deadline', now + timeout)
        decision = complexity(job)
        compact = decision == 'short' and not job.get('_inference_calls')
        if compact:
            prompt = SHORT_PROMPT
            if job.get('_sarcasm') == 'off':
                prompt = 'Ответь по смыслу одной живой репликой до 15 слов. Без разметки.'
            if job.get('_calm'):
                prompt += ' Спокойно и доброжелательно, без иронии и грубости.'
            prompt += persona.instruction(job)
            payload = dict(payload, messages=[dict(role='system', content=prompt),
                          dict(role='user', content=CALL.sub('', job['text'].strip()))],
                          options=dict(payload['options'], num_predict=80))
            payload.pop('format', None)
        elif decision == 'short':
            decision = 'full'

        primary = bot.config['ollama_url'].rstrip('/')
        available = [r for r in ('primary', 'secondary') if now >= self.until.get(r, 0)]
        policy = job.get('_dialogue_models','auto')
        if primary == SECONDARY_URL.rstrip('/') or policy == 'primary':
            available = [r for r in available if r == 'primary']
        if available == ['secondary']:
            decision = 'cooldown'
        busy = bot.jobs.qsize() or bot.analytics_kind == 'visual'
        if len(available) == 2 and compact and (busy or policy=='short_secondary') and not (
                (bot.active_analytics and bot.analytics_kind != 'visual') or bot.analytics_jobs.qsize()):
            available.reverse()
            decision = 'queue' if busy else 'short'

        for route in available:
            remaining = deadline - time.monotonic()
            if remaining < 1 or bot.superseded(job) or len(job.get('_inference_calls', [])) >= 2:
                break
            request = secondary_payload(payload) if route == 'secondary' else payload
            if job.get('_last_route') and job['_last_route'] != route:
                job.setdefault('_metrics', {})['route_changes'] = 1
            job['_last_route'] = route
            if decision in ('transport', 'overload', 'server', 'model', 'empty', 'cooldown'):
                job.setdefault('_metrics', {})['model_switch'] = 1
            url = (SECONDARY_URL if route == 'secondary' else primary) + '/api/chat'
            reserve = len(available) == 2 and not job.get('_inference_calls')
            budget = min(12 if compact else timeout, remaining * (.65 if reserve else 1))
            start = time.monotonic()
            result = None
            pause = 30
            try:
                result = measured_call(task, route, call, url, request, timeout=budget, decision=decision)
                message = result.get('message') if isinstance(result, dict) else None
                content = message.get('content') if isinstance(message, dict) else None
                if isinstance(result, dict) and result.get('error'):
                    reason = 'model'
                elif not isinstance(content, str) or not content.strip():
                    reason = 'empty'
                else:
                    return result
            except (APIError, OSError) as exc:
                code = getattr(exc, 'code', 0)
                if code in (408, 504) or isinstance(exc, TimeoutError):
                    metrics = job.setdefault('_metrics', {})
                    metrics['model_timeouts'] = metrics.get('model_timeouts', 0) + 1
                if code and code not in (404, 408, 429, 500, 502, 503, 504):
                    metrics = job.setdefault('_metrics', {})
                    metrics['model_errors'] = metrics.get('model_errors', 0) + 1
                    raise APIError('dialogue request rejected') from None
                reason = 'overload' if code == 429 else 'server' if code else 'transport'
                pause = max(pause, min(300, getattr(exc, 'retry_after', 0) or 0))
            finally:
                record_generation(job, result, time.monotonic()-start, request['options']['num_ctx'])
            self.until[route] = time.monotonic() + pause
            logging.getLogger('volodymyr').warning(
                'Модель диалога недоступна, маршрут=%s, причина=%s, пауза=%s', route, reason, pause)
            metrics = job['_metrics']
            metrics['model_errors'] = metrics.get('model_errors', 0) + 1
            decision = reason
        raise APIError('dialogue unavailable')
