"""PremierLeague_Goal_Videos posts use an English home-score-away line."""
import re

CHANNEL = 'PremierLeague_Goal_Videos'

_NAMES = {
    'арсенал':'arsenal', 'астон вилла':'aston villa',
    'борнмут':'bournemouth|afc bournemouth', 'брентфорд':'brentford',
    'брайтон':'brighton|brighton and hove albion|brighton & hove albion',
    'челси':'chelsea', 'кристал пэлас':'crystal palace', 'эвертон':'everton',
    'фулхэм':'fulham', 'лидс':'leeds|leeds united', 'ливерпуль':'liverpool',
    'манчестер сити':'manchester city|man city',
    'манчестер юнайтед':'manchester united|man united|man utd|manchester utd',
    'ньюкасл':'newcastle|newcastle united', 'ноттингем форест':'nottingham forest|nottm forest',
    'сандерленд':'sunderland', 'тоттенхэм':'tottenham|tottenham hotspur|spurs',
    'вест хэм':'west ham|west ham united', 'вулверхэмптон':'wolverhampton|wolverhampton wanderers|wolves',
    'ковентри':'coventry|coventry city', 'халл':'hull|hull city', 'ипсвич':'ipswich|ipswich town',
    'лестер':'leicester|leicester city', 'бернли':'burnley', 'саутгемптон':'southampton',
    'шеффилд юнайтед':'sheffield united', 'блэкберн':'blackburn|blackburn rovers',
    'бредфорд':'bradford|bradford city', 'флитвуд':'fleetwood|fleetwood town',
}
for key, base in {'тоттенхэм хотспур':'тоттенхэм', 'ковентри сити':'ковентри',
                  'кристал палас':'кристал пэлас','халл сити':'халл','ипсвич таун':'ипсвич',
                  'лидс юнайтед':'лидс','ньюкасл юнайтед':'ньюкасл','фулхем':'фулхэм',
                  'ноттингэм форест':'ноттингем форест','вест хэм юнайтед':'вест хэм',
                  'брадфорд':'бредфорд','бредфорд сити':'бредфорд'}.items():
    _NAMES[key] = _NAMES[base]

_SCORE = re.compile(r'(?<!\d)(\d{1,2})\s*[-–—:]\s*(\d{1,2})(?!\d)')
_REJECT = re.compile(r'\b(?:disallowed|offside|overturned|cancelled|canceled|ruled out|no goal|'
                     r'penalty missed|misses|saved|red card|yellow card|sent off|highlights|'
                     r'full time|last season|throwback|on this day|aggregate|penalty shootout)\b')


def supported(competition):
    return bool(re.search(r'\b(?:чемпионат англии|апл|премьер-лига англи[ия]|английская премьер-лига|'
                          r'кубок англии|кубок английской лиги|english premier league|premier league|'
                          r'efl cup|fa cup)\b', str(competition).casefold()))


def reason(clip, job):
    if not supported(job.get('competition')):
        return 'other_competition'
    if not -300 <= clip.timestamp-job['created'] <= 1800:
        return 'outside_goal_window'
    text = ' '.join(clip.text.split('💧',1)[0].casefold().split())
    if _REJECT.search(text) or not ('⚽' in text or '🚨' in text or re.search(r'\bgoal\b',text)):
        return 'not_goal_announcement'
    scores = list(_SCORE.finditer(text))
    if len(scores)!=1 or tuple(map(int,scores[0].groups())) != tuple(job['goal']['score']):
        return 'score_mismatch'
    score = scores[0]
    left = text[:score.start()].rstrip(' [（(')
    right = text[score.end():].lstrip(' ]）)')
    for side, part in [('home',left),('away',right)]:
        names = _NAMES.get(job[side].strip().casefold(),'').split('|')
        if not any(name and (re.search(r'(?<!\w)'+re.escape(name)+r'$',part) if side=='home'
                             else re.match(re.escape(name)+r'(?!\w)',part)) for name in names):
            return 'team_mismatch'
    minutes = re.findall(r"(?<!\d)(\d{1,3})(?:\+(\d{1,2}))?(?:['′’]|(?:st|nd|rd|th) minute\b)",text)
    if minutes:
        minute = re.match(r'(\d{1,3})(?:\+(\d{1,2}))?', job['goal'].get('minute',''))
        if not minute or any(abs(int(m)+int(extra or 0)-int(minute[1])-int(minute[2] or 0))>1
                             for m,extra in minutes):
            return 'minute_mismatch'
    return ''
