import os
import json
import sqlite3
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch, Mock

import inference_telemetry as telemetry


class TelemetryTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.path = Path(self.temp.name) / "test.sqlite3"

        self.payload = {
            "model": "qwen3.6:test",
            "messages": [
                {"content": "SECRET_PROMPT"}
            ],
            "options": {
                "num_ctx": 12288,
                "num_thread": 14,
            },
        }

        self.response = {
            "message": {
                "content": "SECRET_ANSWER",
            },
            "done_reason": "stop",
            "prompt_eval_count": 600,
            "prompt_eval_duration": 10_000_000_000,
            "eval_count": 100,
            "eval_duration": 10_000_000_000,
        }

    def rows(self):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM inference_events"
                )
            ]

    def test_success_and_privacy(self):
        call = Mock(return_value=self.response)

        with patch.object(telemetry, "DB_PATH", self.path), \
             patch.dict(os.environ, {"BUBUS_AI_TELEMETRY": "1"}):

            result = telemetry.measured_call(
                "summary",
                "secondary",
                call,
                "http://localhost/api/chat",
                self.payload,
                timeout=140,
            )

        self.assertIs(result, self.response)

        row = self.rows()[0]
        metrics = json.loads(row["metrics"])

        self.assertEqual(row["route"], "secondary")
        self.assertEqual(row["threads"], 14)
        self.assertEqual(row["status"], "response_received")
        self.assertEqual(metrics["tokens_per_second"], 10)
        self.assertEqual(metrics["prompt_tokens_per_second"], 60)

        self.assertNotIn("SECRET_PROMPT", str(row))
        self.assertNotIn("SECRET_ANSWER", str(row))

    def test_error_preserved(self):
        call = Mock(side_effect=TimeoutError("SECRET"))

        with patch.object(telemetry, "DB_PATH", self.path), \
             patch.dict(os.environ, {"BUBUS_AI_TELEMETRY": "1"}):

            with self.assertRaises(TimeoutError):
                telemetry.measured_call(
                    "article", "secondary", call,
                    "http://localhost", self.payload,
                )

        row = self.rows()[0]

        self.assertEqual(
            row["status"],
            "transport_or_call_error",
        )
        self.assertNotIn("SECRET", str(row))

    def test_disabled(self):
        call = Mock(return_value=self.response)

        with patch.object(telemetry, "DB_PATH", self.path), \
             patch.dict(os.environ, {"BUBUS_AI_TELEMETRY": "0"}):

            result = telemetry.measured_call(
                "summary", "secondary", call,
                "http://localhost", self.payload,
            )

        self.assertIs(result, self.response)
        self.assertFalse(self.path.exists())

    def test_database_failure_does_not_break_answer(self):
        call = Mock(return_value=self.response)

        with patch.object(
            telemetry, "connect",
            side_effect=sqlite3.OperationalError,
        ), patch.dict(os.environ, {"BUBUS_AI_TELEMETRY": "1"}):

            result = telemetry.measured_call(
                "summary", "secondary", call,
                "http://localhost", self.payload,
            )

        self.assertIs(result, self.response)


if __name__ == "__main__":
    unittest.main()
