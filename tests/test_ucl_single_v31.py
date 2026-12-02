import unittest
import json

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import football_ucl_single_v31 as single


class UCLSingleTests(unittest.TestCase):

    def setUp(self):

        # Unit tests must not require the private production state directory.
        mapping = SimpleNamespace(read_text=lambda: json.dumps(list(single.mapping.TEAMS.values())))
        override = patch.object(single.v15, 'MAPPING', mapping)
        override.start()
        self.addCleanup(override.stop)

        self.now = datetime.now(timezone.utc)

        self.match = SimpleNamespace(
            id="s365:2549416",
            competition="Лига чемпионов УЕФА",
            home="Барселона",
            away="Манчестер Сити",
            kickoff=self.now.timestamp() + 86400,
            status="scheduled",
        )

    def test_live_match_rejected(self):

        self.match.status = "live"

        with self.assertRaises(single.UCLUnavailable):
            single.calculate_match(self.match, self.now)

    def test_finished_match_rejected(self):

        self.match.status = "finished"

        with self.assertRaises(single.UCLUnavailable):
            single.calculate_match(self.match, self.now)

    def test_past_kickoff_rejected(self):

        self.match.kickoff = self.now.timestamp() - 1

        with self.assertRaises(single.UCLUnavailable):
            single.calculate_match(self.match, self.now)

    def test_other_competition_rejected(self):

        self.match.competition = "Лига Европы"

        with self.assertRaises(single.UCLUnavailable):
            single.calculate_match(self.match, self.now)

    def test_invalid_match_id_rejected(self):

        self.match.id = "unknown:123"

        with self.assertRaises(single.UCLUnavailable):
            single.calculate_match(self.match, self.now)

    def test_invalid_kickoff_rejected(self):

        self.match.kickoff = float("nan")

        with self.assertRaises(single.UCLUnavailable):
            single.calculate_match(self.match, self.now)

    def test_unknown_team_rejected(self):

        self.match.home = "Неизвестная команда"

        with self.assertRaises(ValueError):
            single.calculate_match(self.match, self.now)

    def test_missing_official_fixture_rejected(self):

        with patch.object(
            single.adapter.v23,
            "certified_calendar",
            return_value=(
                {6: [], 7: [], 8: []},
                "test",
            ),
        ):

            with self.assertRaisesRegex(
                single.UCLUnavailable,
                "Cannot uniquely identify",
            ):

                single.calculate_match(self.match, self.now)


if __name__ == "__main__":
    unittest.main()
