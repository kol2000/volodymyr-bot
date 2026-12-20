"""Optional independent, outbound-only Home Assistant agent (paho-mqtt 2.x)."""
import json
import os
import time
from pathlib import Path
from common import STATE

BINARY={'online':'Бот','telegram':'Telegram API','ollama':'Ollama','searxng':'SearXNG',
        'football':'Свежесть трансляций','forecasts':'Полнота прогнозов','backup':'Резервные копии'}
FIELDS='health ai_response_time ai_p95 ai_tokens_per_second ai_queue active_matches forecasts_today missing_forecasts unconfirmed_dates missing_videos video_coverage errors last_backup database_size version'.split()
BASE='bubus/monitor'


def discovery(seconds):
    for name in [*BINARY,*FIELDS]:
        kind='binary_sensor' if name in BINARY else 'sensor'
        uid='bubus_'+name
        payload=dict(name=name.replace('_',' '),unique_id=uid,default_entity_id=kind+'.'+uid,
            device=dict(identifiers=['bubus'],name='Bubus'),availability_topic=BASE+'/availability',
            state_topic=BASE+'/state',value_template='{{ value_json.'+name+' }}',expire_after=3*seconds)
        yield 'homeassistant/'+kind+'/bubus/'+name+'/config',payload


def values(h,a,now):
    if not h.get('checked') or not h['checked']<=now<h['expires']:
        return None
    if not 0<=now-a.get('checked',0)<7200:
        a={}
    video=a.get('football',{}).get('1',{})
    ai=a.get('ai',{})
    groups=ai.get('groups',{})
    revision=h.get('prompt')
    latency=groups.get(revision,{}).get('timings',{}).get('total_seconds',{})
    c=h['coverage']
    data=dict(health=h['status'],ai_response_time=latency.get('mean'),ai_p95=latency.get('p95'),
        ai_tokens_per_second=ai.get('inference',{}).get('speed',{}).get('mean'),ai_queue=h['ai_queue'],
        active_matches=h['active_matches'],forecasts_today=c['expected']-c['missing'] if None not in (c['expected'],c['missing']) else None,
        missing_forecasts=c['missing'],unconfirmed_dates=c['unverified'],missing_videos=video.get('without_clip'),
        video_coverage=video.get('coverage'),errors=h['critical']+h['warnings'],last_backup=h['last_backup'],
        database_size=h['database_size'],version=h['version'])
    for name,component in BINARY.items():
        status=h['components'].get(component,{}).get('status')
        data[name]='ON' if status=='OK' else 'OFF' if status in ('CRITICAL','WARNING') else None
    return data


def main():
    import paho.mqtt.client as mqtt
    interval=max(15,min(int(os.getenv('BUBUS_MQTT_SECONDS','60')),300))
    client=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='bubus-monitor')
    client.username_pw_set(os.environ['BUBUS_MQTT_USER'],os.environ['BUBUS_MQTT_PASSWORD'])
    client.tls_set(ca_certs=os.getenv('BUBUS_MQTT_CA'))
    topic=BASE+'/availability'
    client.will_set(topic,'offline',qos=1,retain=True)
    def connected(c,userdata,flags,reason,properties):
        if not reason.is_failure:
            for t,p in discovery(interval):
                c.publish(t,json.dumps(p),qos=1,retain=True)
    client.on_connect=connected
    client.connect_async(os.environ['BUBUS_MQTT_HOST'],int(os.getenv('BUBUS_MQTT_PORT','8883')),keepalive=45)
    client.loop_start()
    try:
        while True:
            if client.is_connected():
                from operations import read
                try:
                    data=values(read(STATE/'health.json'),read(STATE/'audit/analysis.json'),time.time())
                except (KeyError,ValueError,TypeError):
                    data=None
                if data:
                    client.publish(BASE+'/state',json.dumps(data,allow_nan=False),qos=1)
                client.publish(topic,'online' if data else 'offline',qos=1,retain=True)
            time.sleep(interval)
    finally:
        if client.is_connected():
            client.publish(topic,'offline',qos=1,retain=True).wait_for_publish(3)
        client.disconnect()
        client.loop_stop()


if __name__=='__main__':
    main()
