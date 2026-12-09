import copy
import unittest

from retained_goal_timeline import parse_timeline


class RetainedTimelineTests(unittest.TestCase):

    def setUp(self):
        self.match_id = "s365:123"

        self.timeline = [
            {
                "id": "s365:123:1:0",
                "score": [1, 0],
                "minute": "23′",
                "player": "Игрок А",
                "kind": "goal",
                "description": "Гол",
            },
            {
                "id": "s365:123:1:1",
                "score": [1, 1],
                "minute": "45+1′",
                "player": "Игрок Б",
                "kind": "own-goal",
                "description": "Автогол",
            },
        ]

    def test_complete_timeline(self):
        result = parse_timeline(
            self.timeline, (1, 1), self.match_id
        )
        self.assertEqual(len(result), 2)
        self.assertEqual(result[-1].score, (1, 1))

    def test_missing_goal(self):
        self.assertIsNone(parse_timeline(
            self.timeline[:1], (1, 1), self.match_id
        ))

    def test_wrong_final(self):
        self.assertIsNone(parse_timeline(
            self.timeline, (2, 0), self.match_id
        ))

    def test_duplicate_identity(self):
        data = copy.deepcopy(self.timeline)
        data[1]["id"] = data[0]["id"]

        self.assertIsNone(parse_timeline(
            data, (1, 1), self.match_id
        ))

    def test_wrong_match(self):
        self.assertIsNone(parse_timeline(
            self.timeline, (1, 1), "s365:999"
        ))

    def test_invalid_score_sequence(self):
        data = copy.deepcopy(self.timeline)
        data[0]["score"] = [1, 1]

        self.assertIsNone(parse_timeline(
            data, (1, 1), self.match_id
        ))

    def test_invalid_minute(self):
        data = copy.deepcopy(self.timeline)
        data[0]["minute"] = "неизвестно"

        self.assertIsNone(parse_timeline(
            data, (1, 1), self.match_id
        ))

    def test_missing_player(self):
        data = copy.deepcopy(self.timeline)
        data[0]["player"] = ""

        self.assertIsNone(parse_timeline(
            data, (1, 1), self.match_id
        ))


if __name__ == "__main__":
    unittest.main()
