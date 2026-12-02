"""Streaming upload without blind retries or credential-bearing diagnostics."""
import http.client
import json
from pathlib import Path
import secrets
import ssl

from common import APIError, Telegram
from youtube_media import MAX_UPLOAD


def units(text):
    return len(text.encode('utf-16-le'))//2


class Publisher:
    def __init__(self, token, chat, destination_check=lambda: True):
        self.token, self.chat = token, chat
        self.destination_check=destination_check
        self.telegram = Telegram(token)

    def text(self, value, reply_to):
        if not self.destination_check():raise APIError('destination_changed',403)
        return self.telegram.send(self.chat,value,reply_to=reply_to)

    def video(self, path, caption, info, reply_to=None):
        if not self.destination_check():raise APIError('destination_changed',403)
        path=Path(path)
        if not 12 <= path.stat().st_size <= MAX_UPLOAD or units(caption)>1024:
            raise APIError('invalid_upload',400)
        boundary='bubus-youtube-'+secrets.token_hex(16)
        fields=dict(chat_id=str(self.chat),caption=caption,supports_streaming='true',
                    duration=str(round(info['duration'])),width=str(info['width']),height=str(info['height']))
        if info.get('caption_entities'):
            fields['caption_entities']=json.dumps(info['caption_entities'])
        if reply_to:
            fields['reply_parameters']=json.dumps(dict(message_id=reply_to,allow_sending_without_reply=False))
        prefix=b''.join((f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n').encode() for k,v in fields.items())
        prefix+=(f'--{boundary}\r\nContent-Disposition: form-data; name="video"; filename="video.mp4"\r\nContent-Type: video/mp4\r\n\r\n').encode()
        suffix=f'\r\n--{boundary}--\r\n'.encode()
        conn=http.client.HTTPSConnection('api.telegram.org',timeout=300,context=ssl.create_default_context())
        try:
            conn.putrequest('POST','/bot'+self.token+'/sendVideo')
            conn.putheader('Content-Type','multipart/form-data; boundary='+boundary)
            conn.putheader('Content-Length',str(len(prefix)+path.stat().st_size+len(suffix)))
            conn.endheaders();conn.send(prefix)
            with path.open('rb') as f:
                while chunk:=f.read(64*1024):conn.send(chunk)
            conn.send(suffix)
            response=conn.getresponse();raw=response.read(2_000_001)
            if len(raw)>2_000_000:raise APIError('upload_response_unconfirmed')
            value=json.loads(raw)
            if response.status!=200 or not isinstance(value,dict) or not value.get('ok'):
                code=value.get('error_code',response.status) if isinstance(value,dict) else response.status
                wait=value.get('parameters',{}).get('retry_after',0) if isinstance(value,dict) else 0
                raise APIError('video_upload_rejected',code,wait)
            result=value.get('result',{})
            if not isinstance(result.get('message_id'),int) or not result.get('video') or result.get('chat',{}).get('id')!=self.chat:
                raise APIError('upload_delivery_unconfirmed')
            return result
        except APIError:
            raise
        except (OSError,ValueError,http.client.HTTPException):
            raise APIError('upload_delivery_uncertain') from None
        finally:
            conn.close()
