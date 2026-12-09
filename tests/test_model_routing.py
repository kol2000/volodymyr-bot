import os
import json
import unittest

from unittest.mock import patch

from fact_check import FactChecker, FactError


CONFIG = {
    "ollama_url": "http://192.168.1.186:11434",
    "model": "qwen3:30b-a3b-instruct-2507-q4_K_M",
}

PRIMARY = "http://192.168.1.186:11434/api/chat"
SECONDARY = "http://192.168.1.59:11434/api/chat"

EVIDENCE = [
    {
        "id": 1,
        "title": "Test source",
        "url": "https://www.fifa.com/",
        "text": "Argentina won the FIFA World Cup in 2022.",
    }
]


def valid_response():
    return {
        "done": True,
        "done_reason": "stop",
        "message": {
            "content": json.dumps({
                "verdict": "confirmed",
                "answer": "Аргентина выиграла чемпионат мира.",
                "sources": [1],
            }, ensure_ascii=False)
        },
    }


class ModelRoutingTests(unittest.TestCase):

    def setUp(self):
        self.checker = FactChecker()

        evidence = patch.object(
            self.checker,
            "evidence",
            return_value=(EVIDENCE, 1796730000),
        )

        evidence.start()
        self.addCleanup(evidence.stop)

    def test_disabled_uses_primary_only(self):
        with patch.dict(
            os.environ,
            {"BUBUS_AI_ROUTE_FACTCHECK": "0"},
        ):
            with patch(
                "fact_check.http_json",
                return_value=valid_response(),
            ) as request:

                self.checker.answer("Test claim", CONFIG)

                self.assertEqual(request.call_count, 1)
                self.assertEqual(request.call_args.args[0], PRIMARY)
                self.assertEqual(self.checker.last_route, "primary")

                payload = request.call_args.args[1]
                self.assertEqual(payload["options"]["num_thread"], 16)

    def test_enabled_uses_secondary(self):
        with patch.dict(
            os.environ,
            {"BUBUS_AI_ROUTE_FACTCHECK": "1"},
        ):
            with patch(
                "fact_check.http_json",
                return_value=valid_response(),
            ) as request:

                self.checker.answer("Test claim", CONFIG)

                self.assertEqual(request.call_count, 1)
                self.assertEqual(request.call_args.args[0], SECONDARY)
                self.assertEqual(self.checker.last_route, "secondary")

                payload = request.call_args.args[1]

                self.assertEqual(payload["options"]["num_thread"], 14)
                self.assertEqual(payload["options"]["num_ctx"], 12288)
                self.assertFalse(payload["think"])

    def test_secondary_invalid_json_fallback(self):
        malformed = {
            "message": {"content": "not valid JSON"}
        }

        with patch.dict(
            os.environ,
            {"BUBUS_AI_ROUTE_FACTCHECK": "1"},
        ):
            with patch(
                "fact_check.http_json",
                side_effect=[malformed, valid_response()],
            ) as request:

                self.checker.answer("Test claim", CONFIG)

                self.assertEqual(request.call_count, 2)
                self.assertEqual(
                    request.call_args_list[0].args[0],
                    SECONDARY,
                )
                self.assertEqual(
                    request.call_args_list[1].args[0],
                    PRIMARY,
                )
                self.assertEqual(self.checker.last_route, "primary")

    def test_secondary_api_error_fallback(self):
        from common import APIError

        with patch.dict(
            os.environ,
            {"BUBUS_AI_ROUTE_FACTCHECK": "1"},
        ):
            with patch(
                "fact_check.http_json",
                side_effect=[
                    APIError("test unavailable"),
                    valid_response(),
                ],
            ) as request:

                self.checker.answer("Test claim", CONFIG)

                self.assertEqual(request.call_count, 2)
                self.assertEqual(self.checker.last_route, "primary")

    def test_secondary_truncated_response_fallback(self):
        truncated = valid_response()
        truncated["done_reason"] = "length"

        with patch.dict(
            os.environ,
            {"BUBUS_AI_ROUTE_FACTCHECK": "1"},
        ):
            with patch(
                "fact_check.http_json",
                side_effect=[truncated, valid_response()],
            ) as request:

                self.checker.answer("Test claim", CONFIG)

                self.assertEqual(request.call_count, 2)
                self.assertEqual(self.checker.last_route, "primary")

    def test_both_models_fail(self):
        with patch.dict(
            os.environ,
            {"BUBUS_AI_ROUTE_FACTCHECK": "1"},
        ):
            with patch(
                "fact_check.http_json",
                return_value={"error": "unavailable"},
            ) as request:

                with self.assertRaises(FactError):
                    self.checker.answer("Test claim", CONFIG)

                self.assertEqual(request.call_count, 2)
                self.assertIsNone(self.checker.last_route)


if __name__ == "__main__":
    unittest.main()
