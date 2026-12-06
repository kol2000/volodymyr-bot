from goal_caption_language import goal_evidence_text
"""Conservative scoreboard evidence for recent anonymous domestic goal clips."""
import hashlib,re,subprocess,tempfile
from pathlib import Path

# Broadcast abbreviations, including Latin lookalikes after OCR normalization.
TEAMS={'оренбург':('ОРЕ',),'балтика':('БАЛ','ВАЛ','ВАА','БАА'),'ростов':('РОС',),'крылья советов':('КС','КРС'),
'краснодар':('КРА',),'цска':('ЦСКА',),'зенит':('ЗЕН','3ЕН','SЕН'),'спартак':('СПА',),
'локомотив':('ЛОК',),'рубин':('РУБ',),'динамо':('ДИН',),'динамо махачкала':('ДМХ','МАХ','АМХ'),
'ахмат':('АХМ',),'факел':('ФАК','ФКЛ','ФКА','ОКА'),'родина':('РОД',),'акрон':('АКР',),
'сочи':('СОЧ',),'торпедо':('ТОР',),'пари нн':('ПАР','НН'),'нижний новгород':('ПАР','НН')}
_TRANSLATE=str.maketrans('ABCEHKMOPTX','АВСЕНКМОРТХ')
_CACHE={}

def aliases(team):
    name=' '.join(re.sub(r'[-‐‑–—]', ' ', team.casefold().replace('ё','е')).split())
    if name=='динамо москва':name='динамо'
    return TEAMS.get(name,())

def candidate(clip,job,now):
    from goal_videos import domestic_broadcast,goal_match_reason
    if clip.channel!='matchpremier' or not domestic_broadcast(job.get('competition','')):return False
    # The broadcaster can post before the scoreboard poll creates our job.
    # This tolerance opens OCR only; it is never sufficient evidence by itself.
    if not -180<=clip.timestamp-job['created']<=1800 or now-clip.timestamp<45:return False
    if not all(aliases(job[k]) for k in ('home','away')):return False
    reason=goal_match_reason(clip,job,now)
    semantic=False
    if reason=='narrative_not_goal_clip':
        from goal_caption_semantics import confirms_goal
        semantic=keeper_beaten_caption(clip.text,job) or confirms_goal(clip.text)
    # Text can match two goals by the same scorer. Let ordered team codes and
    # two distinct in-window clocks resolve it; the worker still checks peers.
    if reason not in ('','insufficient_goal_identity','insufficient_narrative_identity','ambiguous_narrative_goal','narrative_context_missing') and not semantic:return False
    if re.search(r'интервью|эфир|размин|трениров|архив|вчера|обзор|повтор|разбор|отмен|офсайд|не засчит|почти|мимо|сейв|сэйв|анонс|реклам|не заб|не попал|спас',goal_evidence_text(clip.text),re.I) and not semantic:return False
    return verified_goal_prefix(job)


def verified_goal_prefix(job):
    """Later missing commentary must not block an already confirmed goal.

    Require every scoring step through this exact event, its presence in the
    fresh match timeline, and no score rollback below it. A gap before the
    target still fails closed. This helper authorizes OCR, not publication.
    """
    target=job.get('goal',{})
    key=lambda g:(tuple(g.get('score',())),g.get('minute'),g.get('player'),g.get('kind'))
    score=tuple(target.get('score',()))
    current=tuple(job.get('match_score',()))
    if len(score)!=2 or len(current)!=2 or any(a<b for a,b in zip(current,score)):return False
    previous=(0,0)
    for g in job.get('match_goals',[]):
        score=tuple(g['score'])
        if tuple(a-b for a,b in zip(score,previous)) not in ((1,0),(0,1)):return False
        if key(g)==key(target):return True
        previous=score
    return False


def keeper_beaten_caption(text,job):
    """Almost catching the ball is not almost scoring; authorize OCR only."""
    from goal_videos import russian_named
    text=goal_evidence_text(text).casefold().replace('ё','е')
    names=job.get('goal',{}).get('player','').split()
    if not names or len(names[-1])<4:return False
    # Do not let an unrelated positive clause override a cancellation/miss.
    stripped=re.sub(r'\bпочти\s+(?:поймал|забрал)\s+мяч\b','',text)
    if stripped==text or re.search(r'отмен|офсайд|не засчит|архив|вчера|обзор|повтор|мимо|сейв|сэйв|не заб|почти|едва|чуть не',stripped):return False
    return bool(re.search(r'\b(?:вратарь|голкипер|кипер)\b',text)
                and re.search(r'\bно\b[^.!?]{0,80}\b(?:быстрее|опередил)\b',text)
                and russian_named(text,names[-1]))

def read_frames(data,focused=False):
    digest=(hashlib.sha256(data).hexdigest(),focused)
    if digest in _CACHE:return _CACHE[digest]
    texts=[]
    try:
        with tempfile.TemporaryDirectory(prefix='bubus-scoreboard-') as tmp:
            root=Path(tmp);video=root/'clip.mp4';video.write_bytes(data)
            for second in ((2,8,12,16,20,24) if focused else (1,2,3,4,6,8)):
                frame=root/'frame.png'
                frame.unlink(missing_ok=True)
                subprocess.run(['ffmpeg','-v','error','-y','-ss',str(second),'-i',str(video),
                    '-vf',('crop=iw*0.20:ih*0.12:iw*0.025:ih*0.025,scale=iw*6:ih*6' if focused else
                           'crop=iw*0.24:ih*0.17:0:0,scale=iw*4:ih*4'),'-frames:v','1',str(frame)],
                    check=True,capture_output=True,timeout=12)
                if not frame.exists():continue
                out=subprocess.run(['tesseract',str(frame),'stdout','-l','rus+eng','--psm','6'],
                    capture_output=True,text=True,check=True,timeout=12)
                texts.append(out.stdout)
    except (OSError,subprocess.SubprocessError):return []
    if len(_CACHE)>=32:_CACHE.pop(next(iter(_CACHE)))
    _CACHE[digest]=texts
    return texts

def evidence(texts,job):
    minute=re.fullmatch(r'(\d+)(?:\+(\d+))?[^\d]*',job['goal']['minute'])
    if not minute:return False
    target=int(minute[1])+int(minute[2] or 0)
    home,away=aliases(job['home']),aliases(job['away'])
    if not home or not away:return False
    hits=[];frames_with_clock=0
    for text in texts:
        normalized=text.upper().translate(_TRANSLATE)
        h=next((m for a in home if (m:=re.search(r'(?<!\w)'+re.escape(a)+r'(?!\w)',normalized))),None)
        a=next((m for v in away if (m:=re.search(r'(?<!\w)'+re.escape(v)+r'(?!\w)',normalized))),None)
        if not h or not a or h.start()>=a.start():continue
        # OCR can lose the colon (2436 = 24:36). Both ordered team codes and
        # two different in-window clocks are still required; never infer a goal
        # from a caption or a single number alone.
        clocks=re.findall(r'\b(\d{1,3}):([0-5]\d)\b',text)
        clocks+=re.findall(r'\b([1-9]\d{1,2})([0-5]\d)\b',text)
        times=[int(m)*60+int(s) for m,s in clocks]
        valid=[t for t in times if max(0,target-1)*60<=t<=target*60+20]
        if valid:frames_with_clock+=1
        hits.extend(valid)
    # Separate frames must corroborate the broadcast clock, not one OCR guess.
    return frames_with_clock>=2 and len(set(hits))>=2

def matches(clip,job,data,now):
    return candidate(clip,job,now) and (evidence(read_frames(data),job) or
                                      evidence(read_frames(data,focused=True),job) or
                                      evidence(read_scoreboard_frames(data),job))


def read_scoreboard_frames(data):
    """Separate the RPL scoreboard's light team/clock boxes from noisy pitch.

    Each item contains teams and clock from the SAME frame. Existing evidence
    still requires ordered clubs and two distinct in-window clocks.
    """
    digest=(hashlib.sha256(data).hexdigest(),'scoreboard')
    if digest in _CACHE:return _CACHE[digest]
    texts=[]
    try:
        with tempfile.TemporaryDirectory(prefix='bubus-scoreboard-tight-') as tmp:
            root=Path(tmp);video=root/'clip.mp4';video.write_bytes(data)
            for second in (1,2,3,4,6,8):
                parts=[]
                for crop,psm in (
                    ('crop=iw*0.075:ih*0.095:iw*0.086:ih*0.046,scale=iw*3:ih*3',6),
                    ('crop=iw*0.052:ih*0.03:iw*0.033:ih*0.11,scale=iw*4:ih*4',7)):
                    frame=root/'frame.png';frame.unlink(missing_ok=True)
                    subprocess.run(['ffmpeg','-v','error','-y','-ss',str(second),'-i',str(video),
                        '-vf',crop,'-frames:v','1',str(frame)],check=True,capture_output=True,timeout=12)
                    if not frame.exists():break
                    out=subprocess.run(['tesseract',str(frame),'stdout','-l','rus+eng','--psm',str(psm)],
                        capture_output=True,text=True,check=True,timeout=12)
                    parts.append(out.stdout)
                if len(parts)==2:texts.append('\n'.join(parts))
    except (OSError,subprocess.SubprocessError):return []
    if len(_CACHE)>=32:_CACHE.pop(next(iter(_CACHE)))
    _CACHE[digest]=texts
    return texts

