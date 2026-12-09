import os
import unittest

from unittest.mock import patch, Mock

from common import APIError
from link_reader import answer


CONFIG = {
    "ollama_url": "http://192.168.1.186:11434",
    "model": "qwen3:30b-a3b-instruct-2507-q4_K_M",
}

PRIMARY = "http://192.168.1.186:11434/api/chat"
SECONDARY = "http://192.168.1.59:11434/api/chat"


def utility():
    return {
        "kind": "links",
        "urls": [],
        "documents": [{
            "title": "Тестовая статья",
            "url": "https://example.com/article",
            "text": "Материал о работе двухпроцессорных серверов.",
            "partial": False,
        }],
    }


def valid_response():
    return {
        "done": True,
        "done_reason": "stop",
        "message": {
            "content": "Статья посвящена работе двухпроцессорных серверов."
        },
    }


class ArticleRoutingTests(unittest.TestCase):

    def run_answer(self, enabled, client):
        with patch.dict(
            os.environ,
            {"BUBUS_AI_ROUTE_ARTICLE": enabled},
        ):
            return answer(
                CONFIG,
                utility(),
                "Перескажи статью",
                call=client,
            )

    def test_primary_when_disabled(self):
        client = Mock(return_value=valid_response())

        self.run_answer("0", client)

        self.assertEqual(client.call_count, 1)
        self.assertEqual(client.call_args.args[0], PRIMARY)
        self.assertEqual(
            client.call_args.args[1]["options"]["num_thread"],
            16,
        )

    def test_secondary_when_enabled(self):
        client = Mock(return_value=valid_response())

        self.run_answer("1", client)

        self.assertEqual(client.call_count, 1)
        self.assertEqual(client.call_args.args[0], SECONDARY)

        payload = client.call_args.args[1]

        self.assertEqual(payload["options"]["num_thread"], 14)
        self.assertEqual(payload["options"]["num_ctx"], 12288)
        self.assertFalse(payload["think"])
        self.assertEqual(payload["keep_alive"], -1)

    def test_api_error_fallback(self):
        client = Mock(side_effect=[
            APIError("test unavailable"),
            valid_response(),
        ])

        result = self.run_answer("1", client)

        self.assertEqual(client.call_count, 2)
        self.assertEqual(client.call_args_list[0].args[0], SECONDARY)
        self.assertEqual(client.call_args_list[1].args[0], PRIMARY)
        self.assertIn("Разбор публикации", str(result))

    def test_empty_response_fallback(self):
        client = Mock(side_effect=[
            {"message": {"content": ""}},
            valid_response(),
        ])

        self.run_answer("1", client)

        self.assertEqual(client.call_count, 2)
        self.assertEqual(client.call_args.args[0], PRIMARY)

    def test_truncated_response_fallback(self):
        truncated = valid_response()
        truncated["done_reason"] = "length"

        client = Mock(side_effect=[
            truncated,
            valid_response(),
        ])

        self.run_answer("1", client)

        self.assertEqual(client.call_count, 2)
        self.assertEqual(client.call_args.args[0], PRIMARY)

    def test_both_models_fail(self):
        client = Mock(return_value={"error": "unavailable"})

        result = self.run_answer("1", client)

        self.assertEqual(client.call_count, 2)
        self.assertIn("с пересказом", str(result))


if __name__ == "__main__":
    unittest.main()
