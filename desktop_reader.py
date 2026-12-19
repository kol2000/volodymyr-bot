"""Nonblocking, verified-file bridge to the isolated official Desktop worker."""
import hashlib
import json
import os
from pathlib import Path
import re
import time

REQUESTS = Path('/var/lib/bubus-desktop-requests')
OUTPUT = Path('/var/lib/bubus-media/verified')


def archive_attached_album(db, chat, message_id, source, caption, items):
    """Archive failed requests only after Telegram confirms a full public album."""
    row=db.execute('''SELECT m.body FROM match_album_trials a JOIN messages m
        USING(chat_id,message_id) WHERE a.chat_id=? AND a.message_id=?
        AND a.source=? AND a.status='attached' ''',(chat,message_id,source)).fetchone()
    if not row or not (row[0] or '').endswith('Видео голов: https://t.me/'+source):
        return []
    if not re.fullmatch(r'(?:idmanvideo|matchpremier)/[1-9]\d{0,11}',source):
        return []
    channel=source.split('/')[0]
    archived=[]
    for post,url in items:
        if type(post) is not int or post<=0 or not url.startswith('https://'):
            continue
        stem=f'{channel}-{post}'
        request=REQUESTS/(stem+'.json')
        status=OUTPUT/(stem+'.status.json')
        try:
            if request.is_symlink() or status.is_symlink() or not request.is_file() or not status.is_file():
                continue
            stamp=request.stat().st_mtime_ns
            if status.stat().st_mtime_ns<stamp or (OUTPUT/(stem+'.mp4')).exists() or (OUTPUT/request.name).exists():
                continue
            job=json.loads(request.read_text())
            result=json.loads(status.read_text()).get('result')
            if not result or result=='ready' or job.get('source')!=f'{channel}/{post}' or job.get('caption')!=caption[:3000]:
                continue
            folder=REQUESTS/'resolved'
            if folder.is_symlink():
                continue
            folder.mkdir(mode=0o700,exist_ok=True)
            target=folder/f'{stem}-album-{message_id}-{stamp}.json'
            if not target.exists() and request.stat().st_mtime_ns==stamp:
                request.rename(target)
                archived.append(post)
        except (OSError,ValueError,AttributeError):
            continue
    return archived


def ready():
    try:
        beat = json.loads((OUTPUT/'heartbeat.json').read_text())
        return (beat.get('version', 0) >= 3 and 0 <= time.time()-beat['checked'] < 600
                and os.access(REQUESTS, os.W_OK))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def download(clip):
    from goal_videos import VideoError, MAX_VIDEO
    if clip.channel not in ('matchpremier','idmanvideo') or not re.fullmatch(r'[1-9][0-9]{0,11}',str(clip.post_id)):
        raise VideoError('desktop_invalid_source')
    stem = f'{clip.channel}-{clip.post_id}'
    source = f'{clip.channel}/{clip.post_id}'
    video, meta = OUTPUT/(stem+'.mp4'), OUTPUT/(stem+'.json')
    try:
        if meta.exists():
            if meta.is_symlink() or video.is_symlink() or meta.stat().st_size > 5000:
                raise VideoError('desktop_invalid_manifest')
            proof = json.loads(meta.read_text())
            if (proof.get('verified_for_automatic_publish') is not True
                    or proof.get('source') != source
                    or proof.get('verified_link') != 'https://t.me/'+source):
                raise VideoError('desktop_unverified_video')
            if not 12 <= video.stat().st_size <= MAX_VIDEO:
                raise VideoError('desktop_invalid_size')
            data = video.read_bytes()
            if (len(data) != proof.get('size') or data[4:8] != b'ftyp'
                    or hashlib.sha256(data).hexdigest() != proof.get('sha256')):
                raise VideoError('desktop_file_changed')
            return data
        if not ready():
            raise VideoError('desktop_unavailable')
        status = OUTPUT/(stem+'.status.json')
        target = REQUESTS/(stem+'.json')
        if status.exists():
            # Only retry a missing caption, never a failed identity or media check.
            if status.is_symlink() or target.is_symlink() or not target.is_file() or video.exists():
                raise VideoError('desktop_check_required')
            stamp=status.stat().st_mtime_ns
            if target.stat().st_mtime_ns>stamp:
                raise VideoError('desktop_pending')
            job=json.loads(target.read_text())
            result=json.loads(status.read_text())
            if (not isinstance(job,dict) or not isinstance(result,dict)
                    or result.get('result')!='caption_not_visible' or result.get('stage')!='find_caption'
                    or job.get('source')!=source or not clip.text.strip()
                    or job.get('caption')!=clip.text[:3000] or type(job.get('retry',0)) is not int
                    or not 0<=job.get('retry',0)<2):
                raise VideoError('desktop_check_required')
            if time.time()-stamp/1e9 < (90,300)[job.get('retry',0)]:
                raise VideoError('desktop_pending')
            import tempfile
            with tempfile.NamedTemporaryFile(dir=REQUESTS,delete=False) as f:
                tmp=Path(f.name)
                try:
                    job['retry']=job.get('retry',0)+1
                    f.write(json.dumps(job,ensure_ascii=False).encode())
                    f.flush()
                    tmp.chmod(0o640)
                    if (target.stat().st_mtime_ns<=stamp and status.stat().st_mtime_ns==stamp
                            and not video.exists() and not meta.exists()):
                        tmp.replace(target)
                finally:
                    tmp.unlink(missing_ok=True)
            raise VideoError('desktop_pending')
        if not target.exists():
            temporary = target.with_suffix('.tmp')
            temporary.write_text(json.dumps(dict(source=source, caption=clip.text[:3000]),ensure_ascii=False), encoding='utf-8')
            temporary.chmod(0o640)
            temporary.replace(target)
    except (OSError, ValueError, TypeError):
        raise VideoError('desktop_bridge_error') from None
    raise VideoError('desktop_pending')
