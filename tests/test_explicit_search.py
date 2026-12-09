import unittest

from explicit_search import explicit_search_request


class ExplicitSearchTests(unittest.TestCase):

    def test_yashin(self):
        result = explicit_search_request(
            "Бубус, проверь, правда ли, что Лев Яшин "
            "получил Золотой мяч в 1963 году?",
            addressed=True,
        )
        self.assertEqual(result["kind"], "factcheck")
        self.assertFalse(result["question"])
        self.assertTrue(result["query"].startswith("Лев Яшин"))

    def test_world_cup(self):
        result = explicit_search_request(
            "Бубус, проверь, правда ли, что Франция "
            "выиграла чемпионат мира по футболу 2022 года?",
            addressed=True,
        )
        self.assertEqual(result["kind"], "factcheck")
        self.assertFalse(result["question"])

    def test_eclipse(self):
        result = explicit_search_request(
            "Бубус, найди в интернете, когда "
            "состоится следующее полное солнечное затмение.",
            addressed=True,
        )
        self.assertEqual(result["kind"], "factcheck")
        self.assertTrue(result["question"])
        self.assertTrue(result["query"].startswith("когда"))

    def test_google(self):
        result = explicit_search_request(
            "Бубус, погугли дату выхода игры",
            addressed=True,
        )
        self.assertEqual(result["kind"], "factcheck")

    def test_private_data(self):
        result = explicit_search_request(
            "Бубус, найди в интернете мой пароль",
            addressed=True,
        )
        self.assertEqual(result["kind"], "fixed")

    def test_private_ip(self):
        result = explicit_search_request(
            "Бубус, проверь адрес 192.168.1.59",
            addressed=True,
        )
        self.assertEqual(result["kind"], "fixed")

    def test_not_addressed(self):
        self.assertIsNone(
            explicit_search_request(
                "Погугли результаты чемпионата мира",
                addressed=False,
            )
        )

    def test_regular_dialogue(self):
        self.assertIsNone(
            explicit_search_request(
                "Бубус, как дела?",
                addressed=True,
            )
        )

    def test_local_find_request(self):
        self.assertIsNone(
            explicit_search_request(
                "Бубус, найди последнее сообщение",
                addressed=True,
            )
        )


if __name__ == "__main__":
    unittest.main()
