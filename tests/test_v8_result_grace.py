import unittest

from datetime import datetime, timedelta, timezone

from football_forecast_v8_single import (
    recent_pending_result,
    single_match_ready,
)


class ResultGraceTests(unittest.TestCase):

    def setUp(self):

        self.kickoff = datetime(
            2026, 12, 1, 20,
            tzinfo=timezone.utc
        )

        self.now = self.kickoff + timedelta(hours=2)

        self.row = dict(
            competition="EPL",
            date="2026-12-01",
            kickoff_candidate_utc=self.kickoff.isoformat(),
            schedule_status="TIMED",
            state_status="STATE_UNAVAILABLE",
            finished=None,
            home_score=None,
            away_score=None,
            result_source=None,
            result_date=None,
        )

        self.info = dict(
            status="BLOCKED",
            unresolved=[self.row],
            quarantined=[],
            undated=[],
        )

    def test_recent_pending_result(self):
        self.assertTrue(
            recent_pending_result(self.row, self.now)
        )

    def test_midnight_does_not_block(self):
        self.assertTrue(
            single_match_ready(self.info, self.now)
        )

    def test_expired_grace(self):
        now = self.kickoff + timedelta(hours=6)
        self.assertFalse(
            single_match_ready(self.info, now)
        )

    def test_before_kickoff(self):
        self.assertFalse(
            recent_pending_result(
                self.row,
                self.kickoff - timedelta(seconds=1)
            )
        )

    def test_quarantined(self):
        self.info["quarantined"] = [self.row]
        self.assertFalse(
            single_match_ready(self.info, self.now)
        )

    def test_partial_score(self):
        self.row["home_score"] = 1
        self.assertFalse(
            single_match_ready(self.info, self.now)
        )

    def test_missing_kickoff(self):
        self.row["kickoff_candidate_utc"] = None
        self.assertFalse(
            single_match_ready(self.info, self.now)
        )

    def test_naive_kickoff(self):
        self.row["kickoff_candidate_utc"] = (
            "2026-12-01T20:00:00"
        )
        self.assertFalse(
            single_match_ready(self.info, self.now)
        )

    def test_wrong_date(self):
        self.row["date"] = "2026-11-30"
        self.assertFalse(
            single_match_ready(self.info, self.now)
        )

    def test_finished_without_result(self):
        self.row["finished"] = True
        self.assertFalse(
            single_match_ready(self.info, self.now)
        )

    def test_missing_field(self):
        del self.row["result_source"]
        self.assertFalse(
            single_match_ready(self.info, self.now)
        )

    def test_old_unresolved_match(self):
        old = dict(self.row)
        old["date"] = "2026-11-30"
        old["kickoff_candidate_utc"] = (
            "2026-11-30T20:00:00+00:00"
        )

        self.info["unresolved"].append(old)

        self.assertFalse(
            single_match_ready(self.info, self.now)
        )


if __name__ == "__main__":
    unittest.main()
