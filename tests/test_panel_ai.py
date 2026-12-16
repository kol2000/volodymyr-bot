import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import panel_ai as ai
from panel_settings import DEFAULTS


class Dashboard(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        db=Mock(path=self.root/'test.sqlite3')
        db.read.return_value={'settings':DEFAULTS}
        self.panel=ai.AI(db)
        self.db=sqlite3.connect(db.path)
        self.addCleanup(self.db.close)
        self.db.executescript('''CREATE TABLE settings(key,value);
          CREATE TABLE quality_runs(id,chat_id,created,outcome,metrics);
          CREATE TABLE inference_events(created,route,status,metrics);''')

    def test_filter_and_latency(self):
        now=time.time()
        for i in range(1,21):
            self.db.execute("INSERT INTO quality_runs VALUES(?,1,?,'sent',?)",
                (i,now,json.dumps(dict(total_seconds=i,queue_seconds=1))))
        self.db.execute("INSERT INTO quality_runs VALUES(30,2,?,'sent','{}')",(now,))
        self.db.execute("INSERT INTO settings VALUES('chat_id','1')")
        self.db.execute("INSERT INTO settings VALUES('ai:runtime',?)",
            (json.dumps(dict(at=now-65,persona='secret',router=True,queues=[])),))
        self.db.commit()
        data=self.panel.read()
        self.assertIsNone(data['runtime'])
        self.assertIsNone(data['services'])
        self.assertNotIn('secret',json.dumps(data))
        self.assertEqual([data['performance'][k] for k in ('count','avg','p50','p95')],[20,11.5,11,20])

    def test_route_metrics(self):
        now=time.time()
        for route in ['primary','secondary','private']:
            self.db.execute("INSERT INTO inference_events VALUES(?,?,'response_received',?)",
                (now,route,json.dumps(dict(output_tokens=90,generation_seconds=3))))
        self.db.commit()
        self.assertEqual(ai.routes(self.panel.db.path,now),dict(primary=1,secondary=1,speed=30))

    def test_offline_without_config_and_cooldown(self):
        with patch('panel_ai.safe_run',return_value={}) as run:
            self.panel.run('check','')
            with self.assertRaises(BlockingIOError):
                self.panel.run('check','')
            run.assert_called_once()

    def test_preview_separation(self):
        def fake(cmd,**kwargs):
            self.assertFalse((Path(kwargs['cwd'])/'state/bot.sqlite3').exists())
            self.assertNotIn('private',kwargs['input'])
            self.assertNotIn('BOT_TOKEN',kwargs['env'])
            return Mock(returncode=0,stdout=json.dumps(dict(answer='ok',seconds=1)))
        with patch('panel_ai.subprocess.run',side_effect=fake):
            result=ai.safe_run(self.root,'preview','hi',dict(DEFAULTS,rules='private'),
                dict(model='test',ollama_url='local',token='private'))
            self.assertEqual(result['answer'],'ok')
