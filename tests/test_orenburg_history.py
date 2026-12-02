import copy,json,unittest
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,goal_match_reason,temporal_candidate
class OrenburgHistoryTests(unittest.TestCase):
    def setUp(self):
        data=json.loads((Path(__file__).parent/'fixtures/matchpremier_orenburg_20261028.json').read_text(encoding='utf-8'))
        self.jobs=data['jobs']; self.clips={c['post_id']:Clip(**c) for c in data['clips']}
    def test_named_scoring_combination_matches_only_scorer(self):
        clip=self.clips[30186]
        found=[j['goal']['score'] for j in self.jobs if not goal_match_reason(clip,j,clip.timestamp+90)]
        self.assertEqual(found,[[0,1]])
    def test_combination_requires_team_and_scorer(self):
        clip=self.clips[30186]
        for caption in ('Навес Максименко нашел Иванова. Такая голевая комбинация Родины.',
                        'Навес Максименко нашел Тимошенко. Такая голевая комбинация Зенита.',
                        'Навес Максименко почти нашел Тимошенко. Такая голевая комбинация Родины.',
                        'Повтор: Навес Максименко нашел Тимошенко. Такая голевая комбинация Родины.'):
            self.assertTrue(goal_match_reason(replace(clip,text=caption),self.jobs[0],clip.timestamp+90),caption)
    def test_two_goal_caption_not_assigned_to_single_goal(self):
        clip=self.clips[30187]
        for j in self.jobs:
            self.assertTrue(goal_match_reason(clip,j,clip.timestamp+90))
            self.assertFalse(temporal_candidate(clip,j,clip.timestamp+90))
