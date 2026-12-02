import unittest

from football_forecast_v8_europe_evaluate import extract_result


def event(league="LaLiga"):
    return {
        "schema": "bubus_v8_europe_result_event_v1",
        "result_identity": {
            "competition": league,
            "match_id": "102383",
            "home_score": 0,
            "away_score": 0,
            "state_status": "RESULT_CORROBORATED",
            "result_source": "football_data_csv+laliga_provider",
        },
        "result_grade": "CORROBORATED_BY_ADAPTER",
        "home": "Espanyol",
        "away": "Getafe",
    }


class EuropeResultTests(unittest.TestCase):

    def test_laliga_corroborated_result_accepted(self):
        result = extract_result("LaLiga", event())
        self.assertEqual(result["match_id"], "102383")
        self.assertEqual(result["home_score"], 0)
        self.assertEqual(result["away_score"], 0)
        self.assertEqual(
            result["grade"],
            "CORROBORATED_BY_ADAPTER"
        )

    def test_laliga_provider_only_rejected(self):
        e = event()
        e["result_grade"] = "PROVIDER_ONLY"

        with self.assertRaises(RuntimeError):
            extract_result("LaLiga", e)

    def test_laliga_wrong_source_rejected(self):
        e = event()
        e["result_identity"]["result_source"] = "unknown"

        with self.assertRaises(RuntimeError):
            extract_result("LaLiga", e)

    def test_laliga_finished_without_corroboration_rejected(self):
        e = event()
        e["result_identity"]["state_status"] = "FINISHED"

        with self.assertRaises(RuntimeError):
            extract_result("LaLiga", e)

    def test_unfinished_result_rejected(self):
        e = event()
        e["result_identity"]["state_status"] = "PreMatch"

        with self.assertRaises(RuntimeError):
            extract_result("LaLiga", e)

    def test_competition_mismatch_rejected(self):
        with self.assertRaises(RuntimeError):
            extract_result("SerieA", event())

    def test_other_leagues_finished_accepted(self):
        for league in ("SerieA", "Ligue1"):
            with self.subTest(league=league):
                e = event(league)
                e["result_identity"]["state_status"] = "FINISHED"
                e["result_identity"]["result_source"] = "provider"
                e["result_grade"] = "PROVIDER_ONLY"

                result = extract_result(league, e)
                self.assertEqual(result["grade"], "PROVIDER_ONLY")

    def test_wrong_schema_rejected(self):
        e = event()
        e["schema"] = "unknown"

        with self.assertRaises(RuntimeError):
            extract_result("LaLiga", e)


if __name__ == "__main__":
    unittest.main()
