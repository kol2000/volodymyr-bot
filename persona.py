"""Stateless choice of expression for dialogue. Never selects a model or a data source."""
import re
import mood

STYLES = {
    'ironic': 'Спорь с мыслью по существу. Для шутки зацепись за конкретную деталь.',
    'calm': 'Говори тепло и спокойно. Поддержи по-человечески. Не оценивай человека и не поучай.',
    'angry': 'Ворчи резко и остро. Высмей предмет или аргумент из реплики. Не называй человека обидными словами. Без угроз и травли.',
    'expert': 'Сначала дай прямой ответ, затем объясни причину и приведи пример, если он поможет.',
    'commentator': 'Передай эмоцию как футбольный комментатор. Ты не видел игру. Используй только названные детали. Не описывай движения, имена и счёт от себя.',
    'analyst': 'Отделяй данные от предположений. Объясни смысл чисел и неопределённость. Не выдумывай статистику.',
}
LEVELS = {'off': 'Без подколов и сарказма.', 'low': 'Допустима лёгкая ирония.',
          'normal': 'Один меткий подкол только к месту.', 'high': 'Сарказм острый, но только по теме. Отвечай чуть наглее. Подцепи конкретную деталь и съязви одной фразой. В дружеской перепалке уместен мат. Не объясняй шутку.'}
SERIOUS = re.compile(r'\b(?:умер(?:ла|ли)?|погиб(?:ла|ли)?|похорон\w*|соболезн\w*|горюю|'
                     r'мне (?:очень )?плохо|в реанимации|не хочу жить|паническая атака)\b')
ANALYSIS = re.compile(r'\b(?:вероятност\w*|статистик\w*|процент\w*|шанс\w*|xg|сравни\w*|аналити\w*)\b|\d\s*%')
EXPLAIN = re.compile(r'\b(?:объясни\w*|разбери|как устроен\w*|почему|подробно|как работает|пошагово)\b')
SPORT = re.compile(r'\b(?:го+л(?:ы|а|ом)?|забил[аи]?|пенальти|сейв\w*|матч\w*|офсайд\w*|футбол\w*|тайм\w*)\b')
EVENT = re.compile(r'\b(пенальти|офсайд|удален|автогол|штанг|перекладин|штрафно|углово|рикошет|сейв|гол(?=(?:а|у|ом|ы|ов)?\b))\w*\b')


def select(job, mode, level, tone, quiet=False):
    text = re.sub(r'«[^»]*»|"[^"]*"|\x60[^\x60]*\x60', ' ', job['text'].casefold())
    serious = bool(SERIOUS.search(text))
    # The classic system prompt already handles the serious rewrite control in the payload.
    # Keep its shared prefix across rewrites, but override any competing manual/auto style.
    override = job.get('response_control') == 'serious' and (mode, level) != ('ironic', 'normal')
    if serious or quiet or tone == 'calm' or override or re.search(
            r'\bбез (?:приколов|сарказма|иронии)\b', text):
        mode = 'calm'
    elif mode == 'auto':
        if re.search(r'\b(?:разнеси|поворчи|пожёстче|пожестче)\b', text):
            mode = 'angry'
        elif tone == 'playful':
            mode = 'ironic'
        elif ANALYSIS.search(text):
            mode = 'analyst'
        elif EXPLAIN.search(text):
            mode = 'expert'
        elif SPORT.search(text):
            mode = 'commentator'
        else:
            mode = 'ironic'
    if mode not in STYLES:
        mode = 'ironic'
    if level not in LEVELS:
        level = 'normal'
    if mode in ('calm', 'analyst'):
        level = 'off'
    elif mode == 'expert' and level != 'off':
        level = 'low'
    job.update(_persona=mode, _sarcasm=level, _calm=mode == 'calm', _serious=serious)


def instruction(job):
    mode = job.get('_persona')
    cue = mood.CUES.get(job.get('_mood'))
    if cue and job.get('_chat_activity'):
        cue += ' Сейчас ты читаешь вопрос и отвечаешь в чате. Скажи об этом в своём стиле. Не выдумывай занятия вне чата.'
    if not mode or (mode == 'ironic' and job['_sarcasm'] == 'normal'):
        return '\n'+cue if cue else ''
    return ('\nТы Бубус. Ответь по-русски на «ты». Суржиковое написание добавит программа. '
            + STYLES[mode] + ' ' + LEVELS[job['_sarcasm']]
            + ' Не придумывай факты и воспоминания.' + ('\n'+cue if cue else ''))


def manual_prompt(original, job):
    if job.get('_sarcasm') != 'off' and job.get('_persona') not in ('commentator','angry'):
        return original
    # Keep the shared context, grounding and safety paragraphs without requesting a roast.
    _, marker, rules = original.partition('Служебный JSON')
    if not marker:
        return original
    return 'Ответь естественно одной короткой репликой по смыслу последней фразы.\n' + marker + rules


def problem(answer, job, previous, *, explanation=False):
    if not job.get('_persona'):
        return None
    words = re.findall(r'\w+', answer.casefold())
    phrase = ' '.join(words)
    if job.get('_serious') and re.search('[a-z]', phrase) and not re.search('[a-z]', job['text'], re.I):
        return 'tone_mismatch'
    if re.search(r'\b(?:процитируй|повтори|переведи)\b', job['text'], re.I):
        return None
    if (job['_persona'] == 'commentator' and not explanation and not job.get('is_reply')
            and not job.get('dialogue_id') and not job.get('quoted_message')):
        source = job['text'].casefold().replace('ё','е')
        if set(EVENT.findall(phrase.replace('ё','е'))) - set(EVENT.findall(source)):
            return 'unsupported_detail'
        if any(detail in phrase and detail not in source for detail in
               ('вытянул ногу','кончиками пальцев','в девятку','в дальний угол','на линии ворот')):
            return 'unsupported_detail'
        if any(score not in source for score in re.findall(r'\b\d{1,2}:\d{1,2}\b',answer)):
            return 'unsupported_detail'
    if re.search(r'\b(?:я тебя (?:убью|прибью)|давайте затравим)\b', phrase):
        return 'tone_mismatch'
    insult = r'(?:идиот|дебил|дурак|мудак|тупица|балбес|тормоз|придурок)'
    if re.fullmatch(r'(?:(?:ну|и|ти|ты|сам|же|вот|какой) )*' + insult, phrase):
        return 'tone_mismatch'
    if re.match(r'^(?:ну )?(?:ты|ти) (?:и )?' + insult + r'\b', phrase):
        return 'tone_mismatch'
    if job['_sarcasm'] == 'off' and re.search(r'\b(?:(?:ты|ти|ну и|эй) (?:и )?' + insult + r'|сам виноват|заткнись)\b', phrase):
        return 'tone_mismatch'
    if len(words) >= 5 and not job.get('_serious') and not job.get('detailed'):
        if sum(re.findall(r'\w+', old.casefold())[-3:] == words[-3:] for old in previous[:5]) >= 2:
            return 'repeated_banter_ending'
    return None
