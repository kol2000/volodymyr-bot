import copy
import json
import sqlite3
import tempfile
import unittest

from pathlib import Path
from dataclasses import replace

from live_football import Match
from retained_goal_timeline import restore, TimelineError


class RestoreTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.path = Path(self.temp.name) / "test.sqlite3"

        self.match = Match(
            id="s365:123",
            competition="Чемпионат Франции",
            home="Ренн",
            away="Брест",
            kickoff=1796573700.0,
            status="finished",
            label="Завершён",
            home_score=1,
            away_score=1,
            url="https://soccer365.ru/games/123/",
        )

        self.job = {
            "home": self.match.home,
            "away": self.match.away,
            "competition": self.match.competition,
            "kickoff": self.match.kickoff,
            "match_url": (
                "https://soccer365.ru/live/match-brest-renn/"
            ),
            "match_score": [1, 1],
            "match_goals": [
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
                    "kind": "goal",
                    "description": "Гол",
                },
            ],
        }

        with sqlite3.connect(self.path) as db:
            db.execute("""
                CREATE TABLE goal_video_jobs (
                    chat_id INTEGER,
                    match_id TEXT,
                    created REAL,
                    payload TEXT
                )
            """)

    def insert(self, job, chat=-100, match_id="s365:123"):
        with sqlite3.connect(self.path) as db:
            db.execute(
                "INSERT INTO goal_video_jobs VALUES (?,?,?,?)",
                (chat, match_id, 1000, json.dumps(job)),
            )

    def test_different_urls(self):
        self.insert(self.job)
        result = restore(self.match, self.path, -100)
        self.assertEqual(len(result.goals), 2)
        self.assertEqual(result.url, self.match.url)

    def test_identical_snapshots(self):
        self.insert(self.job)
        self.insert(self.job)
        result = restore(self.match, self.path, -100)
        self.assertEqual(len(result.goals), 2)

    def test_rounding_but_not_conflicting_minutes(self):
        self.insert(self.job)
        row = copy.deepcopy(self.job)
        row['match_goals'][0]['minute'] = '24′'
        self.insert(row)
        self.assertEqual(len(restore(self.match,self.path,-100).goals),2)
        row['match_goals'][0]['minute'] = '25′'
        self.insert(row)
        with self.assertRaises(TimelineError):
            restore(self.match,self.path,-100)

    def test_disputed_own_goal_isolated_only_in_single_clip_mode(self):
        self.insert(self.job)
        row = copy.deepcopy(self.job)
        row['match_goals'][0].update(player='Другой',kind='own-goal')
        self.insert(row)
        with self.assertRaises(TimelineError):
            restore(self.match,self.path,-100)
        safe = restore(self.match,self.path,-100,allow_partial=True)
        self.assertEqual([g.score for g in safe.goals],[(1,1)])

    def test_conflicting_snapshots(self):
        self.insert(self.job)
        modified = copy.deepcopy(self.job)
        modified["match_goals"][0]["player"] = "Другой игрок"
        self.insert(modified)

        with self.assertRaisesRegex(
            TimelineError, "conflicting_timelines"
        ):
            restore(self.match, self.path, -100)

    def test_other_chat_rejected(self):
        self.insert(self.job, chat=-200)

        with self.assertRaisesRegex(
            TimelineError, "no_complete_timeline"
        ):
            restore(self.match, self.path, -100)

    def test_other_match_rejected(self):
        self.insert(self.job, match_id="s365:999")

        with self.assertRaises(TimelineError):
            restore(self.match, self.path, -100)

    def test_wrong_team_rejected(self):
        self.job["away"] = "ПСЖ"
        self.insert(self.job)

        with self.assertRaises(TimelineError):
            restore(self.match, self.path, -100)

    def test_wrong_kickoff_rejected(self):
        self.job["kickoff"] += 86400
        self.insert(self.job)

        with self.assertRaises(TimelineError):
            restore(self.match, self.path, -100)

    def test_unfinished_match_rejected(self):
        self.insert(self.job)

        with self.assertRaisesRegex(
            TimelineError, "match_not_finished"
        ):
            restore(
                replace(self.match, status="live"),
                self.path,
                -100,
            )


if __name__ == "__main__":
    unittest.main()
