import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from panel_overview import Overview,system_units,safe_text


class OverviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.state=Path(self.temp.name);self.path=self.state/'bot.sqlite3'
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE settings(key,value)')
            db.executemany('INSERT INTO settings VALUES (?,?)',[('chat_id','-100'),('token','"NEVER_RETURN"')])
            db.execute('CREATE TABLE personal_facts(chat_id,user_id,status,expires,value)')
            db.executemany('INSERT INTO personal_facts VALUES (?,?,?,?,?)',[(-100,1,'confirmed',2000,'PRIVATE FACT'),(-200,2,'confirmed',2000,'OTHER CHAT'),(-100,1,'observed',500,'EXPIRED')])
            db.execute('CREATE TABLE chat_archive(chat_id,timestamp,text)')
            db.executemany('INSERT INTO chat_archive VALUES (?,?,?)',[(-100,900,'PRIVATE CHAT'),(-200,800,'OTHER CHAT')])
            db.execute('CREATE TABLE goal_video_jobs(chat_id,status)')
            db.executemany('INSERT INTO goal_video_jobs VALUES (?,?)',[(-100,'pending'),(-200,'failed')])
        self.overview=Overview(self.path,units=lambda:[],clock=lambda:1000)
        (self.state/'config.json').write_text(json.dumps(dict(model='qwen',vision_model='gemma',token='NEVER_RETURN',ollama_url='SECRET_ENDPOINT')))

    def test_summary_is_scoped_and_excludes_private_data(self):
        result=self.overview.chat();serialized=json.dumps(result)
        for secret in ['PRIVATE','OTHER','EXPIRED','NEVER_RETURN','SECRET_ENDPOINT']:
            self.assertNotIn(secret,serialized)
        self.assertEqual(result['memory'],dict(people=1,counts={'confirmed':1}))
        self.assertEqual(result['archive']['messages'],1)
        self.assertEqual(result['video_jobs'],{'pending':1})

    def test_read_only_no_file_creation_and_failure_isolated(self):
        before=self.path.read_bytes();data=self.overview.read()
        self.assertEqual(self.path.read_bytes(),before)
        self.assertFalse((self.state/'youtube_monitor').exists())
        self.assertTrue(data['chat']['available']);self.assertFalse(data['youtube']['available'])
        self.assertFalse(data['forecasts']['available'])

    def test_cache_avoids_repeated_queries(self):
        with patch.object(self.overview,'chat',wraps=self.overview.chat) as read:
            self.overview.read();self.overview.read();self.assertEqual(read.call_count,1)

    def test_health_removes_urls_and_preserves_check_time(self):
        folder=self.state/'health';folder.mkdir()
        (folder/'report.json').write_text(json.dumps(dict(checked=900,components={'Test':dict(status='error',detail='https://secret.example/key',checked=800)})))
        result=self.overview.health()
        self.assertEqual(result['components'][0]['checked'],800)
        self.assertNotIn('secret.example',json.dumps(result))

    def test_youtube_projection_never_returns_chat_or_file_paths(self):
        folder=self.state/'youtube_monitor';folder.mkdir()
        with sqlite3.connect(folder/'monitor.sqlite3') as db:
            db.executescript('CREATE TABLE meta(key,value); CREATE TABLE videos(id,status,discovered,completed); CREATE TABLE deliveries(video_id,seq,payload);')
            db.executemany('INSERT INTO meta VALUES (?,?)',[('started','100'),('chat_id','-100'),('last_poll','999')])
            db.execute("INSERT INTO videos VALUES ('abcdefghijk','published',900,950)")
            db.execute('INSERT INTO deliveries VALUES (?,?,?)',('abcdefghijk',0,json.dumps(dict(caption='Голы\n00:01 Мяч',file='/secret/path'))))
        result=self.overview.youtube()
        self.assertEqual(result['recent'][0]['title'],'Голы')
        self.assertNotIn('chat_id',json.dumps(result));self.assertNotIn('/secret',json.dumps(result))

    def test_corrupt_forecast_is_not_zero_success(self):
        folder=self.state/'football_forecasts/observations';folder.mkdir(parents=True)
        (folder/'bad.json').write_text('{}')
        self.assertFalse(self.overview.read()['forecasts']['available'])

    def test_system_units_fixed_allowlist_and_utc(self):
        from types import SimpleNamespace
        raw='Id=bubus-health.timer\nLoadState=loaded\nActiveState=active\nNextElapseUSecRealtime=Thu 2026-12-03 03:20:00 UTC\n'
        with patch('panel_overview.subprocess.run',return_value=SimpleNamespace(stdout=raw)) as run:
            rows=system_units()
            self.assertEqual(run.call_args.kwargs['env']['TZ'],'UTC')
        row=next(r for r in rows if r['id']=='bubus-health.timer')
        self.assertEqual(row['state'],'active');self.assertIsInstance(row['next'],float)


if __name__=='__main__':unittest.main()
