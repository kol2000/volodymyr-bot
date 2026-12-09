import unittest

from unittest.mock import patch

from fact_check import FactChecker, FactError
from searxng_search import SearchError


class SearxngRoutingTests(unittest.TestCase):

    def setUp(self):
        self.query = "Лев Яшин Золотой мяч 1963"

        self.url = (
            "https://ru.wikipedia.org/wiki/Yashin"
        )

        self.page = (
            "<html><title>Лев Яшин</title>"
            "<body><p>"
            "Лев Яшин получил Золотой мяч в 1963 году. "
            "Советский футболист выступал за московское "
            "Динамо и сборную СССР. "
            "</p><p>"
            + "Лев Яшин получил награду France Football. " * 12
            + "</p></body></html>"
        )

    def test_searxng_reads_real_page(self):

        with patch(
            "searxng_search.search",
            return_value=[
                {
                    "title": "Лев Яшин",
                    "url": self.url,
                }
            ],
        ):
            checker = FactChecker(
                fetch=lambda url: (self.page, url)
            )

            with patch.dict(
                "os.environ",
                {"BUBUS_WEB_SEARCH_SEARXNG": "1"},
            ):
                rows, checked = checker.evidence(
                    self.query
                )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 1)
        self.assertEqual(rows[0]["url"], self.url)
        self.assertIn("1963", rows[0]["text"])

    def test_rejects_private_and_unknown_hosts(self):

        candidates = [
            {
                "title": "Private",
                "url": "https://192.168.1.59/",
            },
            {
                "title": "Unknown",
                "url": "https://unknown.example/",
            },
        ]

        with patch(
            "searxng_search.search",
            return_value=candidates,
        ):
            checker = FactChecker(
                fetch=lambda url: self.fail(
                    "Unsafe URL was fetched"
                )
            )

            with self.assertRaises(FactError):
                checker.search_searxng_evidence(
                    self.query
                )

    def test_failed_page_is_not_evidence(self):

        def fetch(url):
            raise FactError("http_403")

        with patch(
            "searxng_search.search",
            return_value=[
                {
                    "title": "Лев Яшин",
                    "url": self.url,
                    "content": "Search snippet",
                }
            ],
        ):
            checker = FactChecker(fetch=fetch)

            with self.assertRaises(FactError):
                checker.search_searxng_evidence(
                    self.query
                )

    def test_falls_back_to_bing(self):

        requested = []

        def fetch(url):
            requested.append(url)

            if "www.bing.com/search?" in url:
                return (
                    "<rss><channel><item>"
                    "<title>Лев Яшин</title>"
                    f"<link>{self.url}</link>"
                    "</item></channel></rss>",
                    url,
                )

            return self.page, url

        with patch(
            "searxng_search.search",
            side_effect=SearchError(
                "search_unavailable"
            ),
        ):
            checker = FactChecker(fetch=fetch)

            with patch.dict(
                "os.environ",
                {"BUBUS_WEB_SEARCH_SEARXNG": "1"},
            ):
                rows, checked = checker.evidence(
                    self.query
                )

        self.assertEqual(len(rows), 1)

        self.assertTrue(
            any(
                "www.bing.com/search?" in url
                for url in requested
            )
        )


if __name__ == "__main__":
    unittest.main()
