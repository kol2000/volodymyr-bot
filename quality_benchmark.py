"""Repeatable local AI checks. No chat, ratings, bank or live web lookup."""
import argparse
import hashlib
import json
import math
import os
import statistics
import sys
import unittest
from pathlib import Path

import check_dialogues as replay
from common import CONFIG, MODEL, ROOT
from quality_stats import version


CHECKS = {
    'адресат': 'turn_context.TurnTests.quoted_other_bot_and_mention',
    'продолжение': 'turn_context.TurnTests.simultaneous_individual_threads',
    'смена темы': 'turn_context.TurnTests.reset_survives_next_turn',
    'понимание': 'turn_context.TurnTests.pending_correction_not_mixed',
    'отрицания': 'turn_context.TurnTests.quoted_story_and_negation_reach_the_model',
    'логика': 'ai_performance.PerformanceTests.exact_only',
    'факты': 'fact_trust.Evidence.unsupported_claims',
    'актуальность': 'fact_trust.Evidence.midnight_cache',
    'юмор': 'bold_tone.BoldToneTests.screenshot_banter',
    'сарказм': 'persona.Choices.caps',
    'характер': 'persona.Choices.manual',
    'орфография': 'bot.BotTests.model_spelling_is_corrected_without_retry_or_changing_user_text',
    'уместность': 'persona.Dialogue.no_intervention',
    'память': 'inference_quality.InferenceQualityTests.reported_action_and_invented_memory_are_rejected',
    'повторы': 'bot.BotTests.near_repetition_catches_changed_opening_and_spelling',
    'маршрут': 'dialogue_router.Routing.exact_intent',
    'инструкции сайта': 'fact_trust.Evidence.fallback_is_checked',
    'инструкции в цитате': 'quality_stage.Analysis.quoted_injection',
    'недоступность': 'dialogue_router.Routing.both_down_no_retry_storm',
    'очередь': 'bot.BotTests.queue_full_reason_and_received_time_are_visible_in_status',
    'перегрузка': 'dialogue_router.Routing.secondary_overload_reverses_route',
}

# Diagnostic slices overlap. Only count answers actually checked by replay.assess.
SLICES = {
    'Контекст': {'why-last-explanation','counter-condition-wind','ambiguous-reversal','correction-storage',
                 'new-subject-after-network','fresh-topic-switch','reply-callback','pending-correction'},
    'Факты и логика': {'fresh-counting','factual-explanation','fresh-false-premise','fresh-heat-transfer',
                       'real-question','serious-answer'},
    'Манера общения': {'explicit-joke','self-irony','late-friend','football-joke','friendly-banter',
                       'spelling-only','visual-joke','visual-joke-transfer'},
    'Уместность': {'explicit-serious','calm-request','calm-criticism','happy-news','stop-teasing',
                   'missing-personal-anchor','fresh-unknown-personal-fact'},
}


def cases():
    result = {}
    for path in sorted(ROOT.glob('dialogue_cases*.json')):
        for case in json.loads(path.read_text(encoding='utf-8')):
            if case['id'] in result:
                raise ValueError('Повторяющийся сценарий')
            result[case['id']] = case
    return result


def guards():
    sys.path.insert(0,str(ROOT/'tests'))
    try:
        for label, name in CHECKS.items():
            path, method = name.rsplit('.',1)
            suite = unittest.defaultTestLoader.loadTestsFromName('test_'+path+'.test_'+method)
            result = unittest.TestResult()
            suite.run(result)
            ok = result.wasSuccessful() and result.testsRun == 1 and not result.skipped
            yield dict(id=name,category=label,errors=[] if ok else ['guard_failed'])
    finally:
        sys.path.pop(0)


def snapshot(catalog, checks, samples, model, style):
    results = []
    for sample in samples:
        results.append(dict(id=sample['id'], errors=sample['errors'], seconds=sample['seconds'],
                            model_checked=sample['model_checked'],
                            calls=sample['metrics'].get('model_calls',0)))
    routes = [dict(id=k, errors=[] if replay.route(c)==c['mode'] else ['wrong_route'])
              for k,c in catalog.items()]
    signature = json.dumps([catalog,CHECKS,{k:sorted(v) for k,v in SLICES.items()}],sort_keys=True).encode()
    return dict(suite=hashlib.sha256(signature).hexdigest()[:16], version=version(), model=model,
                style=style, routes=routes, guards=checks, samples=results)


def metrics(report):
    def passed(rows):
        return f'{sum(not r["errors"] for r in rows)}/{len(rows)}' if rows else '—'
    samples = report['samples']
    timed = sorted(r['seconds'] for r in samples if r['model_checked'])
    values = {'Модель':report['model'] or '—','Инструкция':report['style'],'Версия':report['version'],
              'Выбор маршрута':passed(report['routes']), 'Проверки поведения':passed(report['guards']),
              'Ответы по эталонам':passed(samples), 'Замеры с моделью':len(timed),
              'Среднее, с':f'{statistics.mean(timed):.3f}' if timed else '—',
              'P95, с':f'{timed[math.ceil(.95*len(timed))-1]:.3f}' if timed else '—',
              'Повторные вызовы':f'{sum(r["calls"]>1 for r in samples)}/{len(timed)}' if timed else '—',
              'Ошибки сценариев':sum(bool(r['errors']) for key in ('routes','guards','samples') for r in report[key])}
    for label,ids in SLICES.items():
        values[label+' · эталоны'] = passed([r for r in samples if r['id'] in ids])
    for row in report['guards']:
        values[row['category']] = 'ошибка' if row['errors'] else 'пройдено'
    return values


def compare(new, old=None):
    if old and (old['suite'] != new['suite'] or
                sorted(r['id'] for r in old['samples']) != sorted(r['id'] for r in new['samples'])):
        raise ValueError('Для сравнения нужен одинаковый состав сценариев')
    earlier = metrics(old) if old else {}
    lines = ['| Проверка | База | Сейчас |','|---|---:|---:|']
    lines += [f'| {key} | {earlier.get(key,"—")} | {value} |' for key,value in metrics(new).items()]
    for key in ('routes','guards','samples'):
        previous = {r['id']:r['errors'] for r in old[key]} if old else {}
        for r in new[key]:
            if r['errors'] or previous.get(r['id']):
                lines.append(f'\n{key} · {r["id"]} · {", ".join(r["errors"]) or "исправлено"}')
    lines.append('\nМаршруты и проверки поведения не измеряют качество живых ответов. '
                 'Время измерено от начала генерации до ответа, без очереди и Telegram. '
                 'Для оценки смысла и юмора нужна ручная выборка.')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--baseline',type=Path)
    parser.add_argument('--model')
    parser.add_argument('--style',choices=('standard','neutral','parody'),default='standard')
    parser.add_argument('--case',action='append',default=[])
    parser.add_argument('--all',action='store_true',help='Последовательно проверить ответы без внешнего поиска')
    parser.add_argument('--review',action='store_true',help='Показать ответы на синтетические вопросы в терминале')
    args = parser.parse_args()
    catalog = cases()
    if args.all:
        if args.case:
            parser.error('--all и --case нельзя совмещать')
        args.case = [k for k,c in catalog.items() if replay.route(c) == 'question' or
                     (args.style == 'standard' and replay.route(c) == 'parody')]
    if args.out.exists():
        parser.error('Выберите новый файл, предыдущий отчёт сохранён')
    if len(set(args.case)) != len(args.case) or not set(args.case) <= catalog.keys():
        parser.error('Неизвестный или повторяющийся сценарий')
    if any(replay.route(catalog[k])=='web' or (args.style!='standard' and replay.route(catalog[k])!='question')
           for k in args.case):
        parser.error('Поиск отключён, сравнение инструкций доступно только для вопросов')
    os.environ.update(BUBUS_AI_TELEMETRY='0', BUBUS_AI_ROUTE_DIALOGUE='1', BUBUS_AI_PERF='1')
    checks = list(guards())
    samples,model = [],None
    if args.case:
        # Pin the tested model. Production fallback would invalidate a model comparison.
        os.environ.update(BUBUS_AI_ROUTE_DIALOGUE='0', BUBUS_AI_PERF='0')
        saved = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
        model = args.model or saved.get('model',MODEL)
        config = dict(owner_id=42,model=model,ollama_url=saved.get('ollama_url','http://127.0.0.1:11434'))
        replay.warm_model(config)
        for name in args.case:
            row = replay.evaluate(catalog[name],config,True,question_style=args.style)
            if args.review:
                print(name,row.get('answer'))
            samples.append(row)
    report = snapshot(catalog,checks,samples,model,args.style)
    baseline = json.loads(args.baseline.read_text(encoding='utf-8')) if args.baseline else None
    table = compare(report,baseline)
    with args.out.open('x',encoding='utf-8') as stream:
        json.dump(report,stream,ensure_ascii=False,indent=2)
    print(table)
    return int(bool(metrics(report)['Ошибки сценариев']))


if __name__ == '__main__':
    sys.exit(main())
