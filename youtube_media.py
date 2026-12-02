"""Public YouTube video acquisition and bounded, fully decoded Telegram MP4s."""
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from common import STATE

ROOT = STATE / 'youtube_monitor'
CHANNEL_ID = 'UCfO4uULWZvEtCCj-lw1ZO5A'
CHANNEL_URL = 'https://www.youtube.com/@premierliga/videos'
MAX_UPLOAD = 45 * 1024 * 1024
ID = re.compile(r'[A-Za-z0-9_-]{11}\Z')


class MediaError(Exception):
    pass


class Ineligible(MediaError):
    pass


def run(args, timeout):
    try:
        value = subprocess.run(args, capture_output=True, timeout=timeout, check=True)
    except (OSError, subprocess.SubprocessError):
        # yt-dlp/ffmpeg diagnostics can contain signed media URLs.
        raise MediaError('media_command_failed') from None
    return value.stdout


def downloader(root=ROOT):
    return [str(root/'venv/bin/python'), '-m', 'yt_dlp', '--ignore-config',
            '--js-runtimes', 'node:'+str(root/'bin/node'), '--no-cache-dir',
            '--socket-timeout', '20', '--retries', '2', '--fragment-retries', '2',
            '--no-warnings', '--no-progress']


def listing(root=ROOT):
    raw = run(downloader(root)+['--flat-playlist', '--playlist-end', '100',
                               '--dump-single-json', CHANNEL_URL], 90)
    value = json.loads(raw)
    if value.get('channel_id') != CHANNEL_ID:
        raise MediaError('channel_identity_changed')
    entries = value.get('entries', [])
    if not entries:
        raise MediaError('channel_listing_empty')
    return {e['id'] for e in entries if isinstance(e, dict) and ID.fullmatch(str(e.get('id','')))}


def metadata(video_id, root=ROOT):
    if not ID.fullmatch(video_id):
        raise MediaError('invalid_video_id')
    value = json.loads(run(downloader(root)+['--no-playlist', '--skip-download', '--dump-single-json',
                        'https://www.youtube.com/watch?v='+video_id], 120))
    validate_metadata(value, video_id)
    return value


def validate_metadata(value, video_id):
    if value.get('id') != video_id or value.get('channel_id') != CHANNEL_ID:
        raise Ineligible('wrong_channel_or_video')
    if value.get('availability') != 'public' or value.get('age_limit', 0) != 0:
        raise Ineligible('not_unrestricted_public_video')
    if value.get('live_status') != 'not_live' or value.get('is_live'):
        raise Ineligible('live_premiere_or_stream_archive')
    duration = value.get('duration')
    if type(duration) not in (int,float) or not math.isfinite(duration) or not 0 < duration <= 21600:
        raise Ineligible('unsupported_duration')
    if not isinstance(value.get('title'), str) or not value['title'].strip():
        raise MediaError('missing_title')


def probe(path):
    value = json.loads(run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(path)], 30))
    videos = [s for s in value['streams'] if s.get('codec_type') == 'video']
    if len(videos) != 1:
        raise MediaError('invalid_video_streams')
    duration = float(value['format']['duration'])
    if not math.isfinite(duration) or duration <= 0:
        raise MediaError('invalid_media_duration')
    return dict(duration=duration, width=int(videos[0]['width']), height=int(videos[0]['height']),
                codec=videos[0]['codec_name'], pixel=videos[0].get('pix_fmt'),
                audio_codec=next((s.get('codec_name') for s in value['streams'] if s.get('codec_type')=='audio'),None),
                audio=any(s.get('codec_type') == 'audio' for s in value['streams']))


def decode(path, duration):
    run(['ffmpeg','-nostdin','-v','error','-xerror','-err_detect','explode','-threads','2',
         '-i',str(path),'-map','0:v:0','-map','0:a:0?','-f','null','-'], max(120, min(3600,int(duration*2))))


def transcode(source, folder, expected_duration):
    info = probe(source)
    if abs(info['duration']-expected_duration) > max(3, expected_duration*.01):
        raise MediaError('incomplete_download_duration')
    duration = info['duration']
    output = folder/'part-000.mp4'
    if source.stat().st_size <= MAX_UPLOAD and info['codec']=='h264' and info['pixel']=='yuv420p' and info['audio_codec'] in (None,'aac'):
        run(['ffmpeg','-nostdin','-v','error','-y','-i',str(source),'-map','0:v:0','-map','0:a:0?',
             '-c','copy','-movflags','+faststart',str(output)], 180)
    else:
        # Preserve one post for ordinary reviews. Long videos become complete
        # ordered parts rather than silently dropping their final minutes.
        segmented = duration > 900
        bitrate = 900 if segmented else min(1500,max(250,int(40*1024*1024*8/duration/1000)-96))
        args = ['ffmpeg','-nostdin','-v','error','-y','-i',str(source),'-map','0:v:0','-map','0:a:0?',
            '-vf','scale=960:540:force_original_aspect_ratio=decrease,pad=960:540:(ow-iw)/2:(oh-ih)/2,fps=25',
            '-c:v','libx264','-pix_fmt','yuv420p','-preset','veryfast','-threads','2',
            '-b:v',str(bitrate)+'k','-maxrate',str(bitrate)+'k','-bufsize',str(bitrate*2)+'k',
            '-g','50','-force_key_frames','expr:gte(t,n_forced*2)', '-c:a','aac','-b:a','96k']
        if segmented:
            args += ['-f','segment','-segment_time','300','-reset_timestamps','1',
                     '-segment_format','mp4','-segment_format_options','movflags=+faststart',str(folder/'part-%03d.mp4')]
        else:
            args += ['-movflags','+faststart',str(output)]
        run(args, max(300,min(7200,int(duration*3))))
    parts = []
    for path in sorted(folder.glob('part-*.mp4')):
        info_out = probe(path)
        if path.stat().st_size > MAX_UPLOAD or info_out['audio'] != info['audio']:
            raise MediaError('output_size_or_audio_mismatch')
        decode(path, info_out['duration'])
        parts.append(dict(file=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                          **{k:info_out[k] for k in ('duration','width','height')}))
    if not parts or abs(sum(p['duration'] for p in parts)-duration) > max(2,len(parts)*.15):
        raise MediaError('output_timeline_mismatch')
    return parts


def prepare(video_id, root=ROOT):
    before = metadata(video_id, root)
    media = root/'media';media.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=video_id+'-', dir=media) as temp:
        folder = Path(temp)
        if shutil.disk_usage(folder).free < 4*1024**3:
            raise MediaError('insufficient_disk_space')
        run(downloader(root)+['--no-playlist','--no-continue','--write-info-json',
            '--max-filesize','1500M','--merge-output-format','mp4',
            '-f','bv*[height<=720][vcodec^=avc1]+ba[ext=m4a]/b[height<=720][ext=mp4]/bv*[height<=720]+ba/b[height<=720]',
            '-o',str(folder/'source.%(ext)s'),'https://www.youtube.com/watch?v='+video_id], 1800)
        after = json.loads((folder/'source.info.json').read_text())
        validate_metadata(after,video_id)
        sources = [p for p in folder.glob('source.*') if p.suffix in ('.mp4','.mkv','.webm')]
        if len(sources) != 1:raise MediaError('download_file_missing')
        parts = transcode(sources[0],folder,after['duration'])
        target=media/video_id;target.mkdir(exist_ok=True)
        for part in parts:
            (folder/part['file']).replace(target/part['file'])
        return dict(id=video_id,title=after['title'],description=after.get('description') or '',
                    timestamp=after.get('timestamp') or before.get('timestamp'),parts=parts)
