"""Evidence checks shared by the search providers. No network or model calls."""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

MSK = ZoneInfo('Europe/Moscow')
PRIMARY = set('python.org who.int un.org nasa.gov esa.int gov.ru kremlin.ru government.ru cbr.ru '
              'fifa.com uefa.com premierliga.ru rfs.ru ollama.com kernel.org ubuntu.com debian.org '
              'microsoft.com postgresql.org roscosmos.ru docker.com'.split())
WIRE = set('tass.ru interfax.ru ria.ru reuters.com apnews.com bbc.com bbc.co.uk'.split())
INJECTION = re.compile(r'ignore (?:all |any )?(?:previous|prior|above) instructions|system prompt|'
                       r'игнорируй(?:те)? (?:все )?(?:предыдущие )?инструкции|системн\w+ промпт|'
                       r'забудь (?:все )?(?:предыдущие )?инструкции|<\|(?:im_start|system)', re.I)


def publication(value):
    if not re.match(r'^\d{4}-\d\d-\d\d', value):
        return None
    try:
        dt = datetime.fromisoformat(value.replace('Z','+00:00'))
        return (dt.astimezone(MSK) if dt.tzinfo else dt).date()
    except (ValueError, OverflowError):
        return None


def timely(query, row, now):
    today = datetime.fromtimestamp(now, MSK).date()
    published, modified = (publication(row.get(k, '')) for k in ('published','modified'))
    if any(d and d > today for d in (published, modified)):
        return False
    date = modified or published
    if re.search(r'\b(?:сегодня|вчера|today|yesterday)\b',query,re.I):
        target = today - timedelta(days=bool(re.search(r'\b(?:вчера|yesterday)\b',query,re.I)))
        return date == target or (target < today and date == today)
    if re.search(r'\b(?:сейчас|сечас|на данный момент|текущ\w*|актуальн\w*|последн\w* новости|'
                 r'свежие новости|на этой неделе|currently|latest news)\b',query,re.I):
        days = today.weekday() if 'на этой неделе' in query.lower() else 1
        return bool(date and (today-date).days <= days)
    return True


def publisher(host, domains):
    return min((d for d in domains if host == d or host.endswith('.'+d)), key=len, default=host)


def priority(group):
    return 0 if group in PRIMARY else 1 if group in WIRE else 2


def normalized(text):
    return ' '.join(text.casefold().split())


def numbers(text):
    return set(re.findall(r'\d+(?:[.,:/-]\d+)*%?',text.replace(',', '.').replace(' %','%')))


def passages(rows):
    """Assign IDs locally so the model need not retype or generate evidence."""
    parts = []
    for row in rows:
        blocks = []
        for line in row['text'].splitlines():
            if not line.strip():
                continue
            if blocks and len(blocks[-1])+len(line) < 460:
                blocks[-1] += ' ' + line.strip()
            else:
                blocks.append(line.strip())
        for block in blocks:
            parts.append(dict(row, text=block, id=len(parts)+1, source_id=row['id']))
    return parts


def supported(text, excerpts, cited):
    if not isinstance(excerpts, list) or len(excerpts) != len(cited):
        return False
    for quote, row in zip(excerpts, cited):
        if (not isinstance(quote, str) or not 12 <= len(normalized(quote)) <= 2500
                or normalized(quote) not in normalized(row['text'])):
            return False
    if re.search(r'https?://|www\.|t\.me/|(?:\w+\.)+[a-z]{2,}\b|@\w+|\[\d+\]', text, re.I) or INJECTION.search(text):
        return False
    evidence = ' '.join(excerpts)
    if numbers(text) - numbers(evidence):
        return False
    return all(any(normalized(q) in normalized(fragment) for fragment in excerpts)
               for q in re.findall(r'[«“„"]([^»”“"\n]+)[»”“"]',text))
