import copy
import unittest

import football_europe_laliga_calendar_v1 as v1
import football_europe_laliga_calendar_v2 as v2


def season():
    teams = list(range(1, 21))
    matches = []

    for week in range(19):
        for i in range(10):
            home = teams[i]
            away = teams[19-i]

            for reverse in (False, True):
                h, a = (away, home) if reverse else (home, away)

                matches.append({
                    "id": 100000 + len(matches),
                    "season": {"id": v1.EXPECTED_SEASON},
                    "competition": {"id": v1.EXPECTED_COMPETITION},
                    "home_team": {
                        "id": h,
                        "name": f"Team {h}"
                    },
                    "away_team": {
                        "id": a,
                        "name": f"Team {a}"
                    },
                    "gameweek": {
                        "shortname": f"J{week+1+(19 if reverse else 0)}"
                    },
                    "status": "PreMatch",
                    "date": "2027-03-01T20:00:00+00:00"
                })

        teams = [teams[0], teams[-1]] + teams[1:-1]

    return matches


class LaLigaCalendarTests(unittest.TestCase):

    def setUp(self):
        self.raw = season()

    def test_complete_season(self):
        calendar, statuses = v1.normalize(self.raw)
        self.assertEqual(len(calendar), 380)
        self.assertEqual(len(statuses), 380)

    def test_missing_upcoming_date_v1(self):
        del self.raw[0]["date"]
        calendar, _ = v1.normalize(self.raw)

        self.assertIsNone(calendar[0]["date"])
        self.assertIsNone(calendar[0]["kickoff_utc"])
        self.assertEqual(
            calendar[0]["schedule_status"],
            "DATE_UNCONFIRMED"
        )

    def test_missing_upcoming_date_v2(self):
        del self.raw[0]["date"]
        content, _ = v2.normalize_stable(self.raw)
        match = content["matches"][0]

        self.assertIsNone(match["date"])
        self.assertIsNone(match["source_date_utc"])
        self.assertIsNone(match["kickoff_utc"])
        self.assertEqual(
            match["schedule_status"],
            "DATE_UNCONFIRMED"
        )

    def test_missing_finished_date_rejected(self):
        del self.raw[0]["date"]
        self.raw[0]["status"] = "FullTime"

        for normalize in (v1.normalize, v2.normalize_stable):
            with self.subTest(normalize=normalize.__name__):
                with self.assertRaisesRegex(
                    RuntimeError, "Missing date"
                ):
                    normalize(self.raw)

    def test_timezone_required(self):
        self.raw[0]["date"] = "2027-03-01T20:00:00"

        with self.assertRaisesRegex(RuntimeError, "Timezone missing"):
            v2.normalize_stable(self.raw)

    def test_status_does_not_change_calendar_identity(self):
        before, _ = v2.normalize_stable(self.raw)
        self.raw[0]["status"] = "FullTime"
        after, _ = v2.normalize_stable(self.raw)

        self.assertEqual(
            v2.content_id(before),
            v2.content_id(after)
        )

    def test_confirmed_date_changes_calendar_identity(self):
        del self.raw[0]["date"]
        before, _ = v2.normalize_stable(self.raw)

        self.raw[0]["date"] = "2027-03-01T20:00:00+00:00"
        after, _ = v2.normalize_stable(self.raw)

        self.assertNotEqual(
            v2.content_id(before),
            v2.content_id(after)
        )

    def test_input_not_modified(self):
        del self.raw[0]["date"]
        original = copy.deepcopy(self.raw)

        v1.normalize(self.raw)
        v2.normalize_stable(self.raw)

        self.assertEqual(self.raw, original)


if __name__ == "__main__":
    unittest.main()
