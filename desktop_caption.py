"""Find a candidate on Telegram Desktop. The worker must still verify Copy Post Link."""
import re
import unicodedata


def compact(value):
    folded = unicodedata.normalize('NFKD', value.casefold())
    return ''.join(ch for ch in folded if ch.isalnum()).replace('ı', 'i')


def locate_caption(rows, caption, locate):
    # A reply preview may repeat the teams. Prefer the actual score line.
    match = re.search(r'(\d{1,2})\s*[:–-]\s*(\d{1,2})', caption)
    if match:
        left = re.findall(r'[^\W\d_]+', caption[:match.start()])
        right = re.findall(r'[^\W\d_]+', caption[match.end():])
        if left and right:
            home, away = compact(left[-1]), compact(right[0])
            if min(len(home),len(away)) >= 3:
                for row in rows:
                    y = int(row['top']) + int(row['height'])//2
                    if y < 90:
                        continue
                    line = sorted((r for r in rows if abs(int(r['top'])+int(r['height'])//2-y)<=9),
                                  key=lambda r:int(r['left']))
                    text = ''.join(compact(r['text']) for r in line)
                    if home+''.join(match.groups())+away in text:
                        first = next((r for r in line if home in compact(r['text'])),row)
                        return int(first['left'])+int(first['width'])//2,y
        # A quoted card can show the same teams and a different score. When
        # OCR drops the score, anchor to the scorer and minute below the video.
        tail=caption[match.end():].split('@')[0]
        minute=re.search(r'\b(\d{1,3})(?:\+\d+)?\s*[\x60´’′\x27°]',tail)
        if minute:
            names=re.findall(r'[^\W\d_]+',tail[:minute.start()])[1:]
            for name in reversed(names):
                key=compact(name)
                if len(key)<3:
                    continue
                hits=[r for r in rows if compact(r['text'])==key and int(r['top'])>=90 and any(
                    abs(int(m['top'])-int(r['top']))<=9 and 0<int(m['left'])-int(r['left'])<310
                    and compact(m['text'])==minute[1] for m in rows)]
                if len(hits)==1:
                    r=hits[0]
                    return int(r['left'])+int(r['width'])//2,int(r['top'])+int(r['height'])//2
    tokens = re.findall(r'[А-Яа-яЁёA-Za-z0-9]+', caption)
    for offset in range(max(1,len(tokens)-2)):
        try:
            return locate(rows,' '.join(tokens[offset:offset+3]))
        except ValueError:
            pass
    # Accents, a merged score and curly quotes often defeat word-based OCR.
    # A single distinctive word may select a card for the exact link check only.
    for word in sorted(re.findall(r'[^\W\d_]+', caption if not match else ''),key=len,reverse=True):
        key = compact(word)
        if len(key)<5 or key in ('idmanvideo','matchpremier'):
            continue
        hits = [r for r in rows if compact(r['text'])==key and int(r['top'])>=90]
        if len(hits)==1:
            r=hits[0]
            return int(r['left'])+int(r['width'])//2,int(r['top'])+int(r['height'])//2
    raise ValueError('caption_not_visible')


def find_caption(folder, caption, screen, locate, sleep):
    for index,language in enumerate(('eng+rus','eng','eng+rus')):
        if index:
            sleep(2*index)
        try:
            return locate_caption(screen(folder,language),caption,locate)
        except ValueError as exc:
            if str(exc)!='caption_not_visible' or index==2:
                raise
