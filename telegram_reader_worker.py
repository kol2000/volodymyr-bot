"""Read only the requested public goal video using a dedicated user session."""
import asyncio
import json
import os
import re
import sys
import time
import subprocess
from pathlib import Path
from common import STATE
from telegram_reader import CREDENTIALS

MAX_INPUT=200*1024*1024
MAX_OUTPUT=45*1024*1024
class ReaderError(Exception): pass

def normalized(text):
    return ' '.join((text or '').split())

def validate_message(message, expected):
    if (not message or message.id!=expected['post_id'] or
        abs(message.date.timestamp()-expected['timestamp'])>1 or
        normalized(message.message)!=normalized(expected['text'])):
        raise ReaderError('reader_changed_post')
    if (getattr(message,'noforwards',False) or message.grouped_id or not message.video or
        message.video.mime_type!='video/mp4'):
        raise ReaderError('reader_unsupported_media')
    if not 0<message.video.size<=MAX_INPUT:
        raise ReaderError('reader_media_too_large')

def encode(source,output):
    from attach_match_album import probe
    import imageio_ffmpeg
    ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
    duration,sound=probe(ffmpeg,source)
    if not 0<duration<=180: raise ReaderError('reader_unsupported_media')
    if source.stat().st_size<=MAX_OUTPUT:
        source.replace(output);return
    result=subprocess.run([ffmpeg,'-nostdin','-v','error','-y','-i',str(source),
        '-map','0:v:0','-map','0:a:0?','-vf','scale=960:540:force_original_aspect_ratio=decrease,pad=960:540:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=25',
        '-c:v','libx264','-threads','2','-preset','veryfast','-crf','24','-pix_fmt','yuv420p',
        '-c:a','aac','-b:a','96k','-movflags','+faststart',str(output)],capture_output=True,timeout=180)
    if result.returncode or not output.is_file() or output.stat().st_size>MAX_OUTPUT:
        raise ReaderError('reader_media_too_large')
    final,final_sound=probe(ffmpeg,output)
    if abs(final-duration)>0.5 or sound!=final_sound: raise ReaderError('reader_unsupported_media')

async def receive(request,config):
    from telethon import TelegramClient
    from telethon.errors import FloodWaitError
    blocked=CREDENTIALS.parent/'blocked_until'
    if blocked.exists() and float(blocked.read_text())>time.time(): raise ReaderError('reader_flood_wait')
    client=TelegramClient(str(CREDENTIALS.parent/'reader'),config['api_id'],config['api_hash'],
                          receive_updates=False,flood_sleep_threshold=0,request_retries=1,connection_retries=1)
    try:
        await client.connect()
        if not await client.is_user_authorized(): raise ReaderError('reader_unauthorized')
        entity=await client.get_entity(request['channel'])
        if getattr(entity,'noforwards',False): raise ReaderError('reader_unsupported_media')
        message=await client.get_messages(entity,ids=request['post_id'])
        validate_message(message,request)
        output=Path(request['output']);source=output.with_name('source.mp4')
        count=0
        with source.open('wb') as stream:
            async for chunk in client.iter_download(message.media):
                count+=len(chunk)
                if count>MAX_INPUT: raise ReaderError('reader_media_too_large')
                stream.write(chunk)
        if count!=message.video.size: raise ReaderError('reader_failed')
        validate_message(await client.get_messages(entity,ids=request['post_id']),request)
        encode(source,output)
    except FloodWaitError as error:
        blocked.write_text(str(time.time()+error.seconds))
        raise ReaderError('reader_flood_wait') from None
    finally:
        await client.disconnect()

def main():
    import fcntl
    os.umask(0o077)
    req=json.loads(sys.stdin.read(16000))
    if req.get('channel') not in ('matchpremier','idmanvideo') or type(req.get('post_id')) is not int or req['post_id']<=0:
        raise ReaderError('reader_failed')
    output=Path(req['output']).resolve()
    if output.parent.parent!=STATE.resolve() or not output.parent.name.startswith('telegram-media-') or output.name!='video.mp4':
        raise ReaderError('reader_failed')
    config=json.loads(CREDENTIALS.read_text())
    if config.get('enabled') is not True: raise ReaderError('reader_unauthorized')
    with (CREDENTIALS.parent/'lock').open('w') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise ReaderError('reader_busy') from None
        asyncio.run(asyncio.wait_for(receive(req,config),timeout=420))

if __name__=='__main__':
    try: main()
    except ReaderError as error: print(str(error));sys.exit(1)
    except Exception: print('reader_failed');sys.exit(1)
