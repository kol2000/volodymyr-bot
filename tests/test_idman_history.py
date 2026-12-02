import dataclasses
import json
from pathlib import Path
import unittest
from goal_videos import Clip, matches_goal, named, norm


class IdmanHistoryTests(unittest.TestCase):
    def setUp(self):
        self.data=json.loads((Path(__file__).parent/'fixtures/idman_galatasaray_20261026.json').read_text(encoding='utf-8'))

    def test_all_neighbouring_posts_only_match_their_own_goal(self):
        expected={7334:[1,0],7335:[2,0],7336:[2,1]}
        for p in self.data['posts']:
            clip=Clip('idmanvideo',p['post_id'],p['timestamp'],p['text'],'https://cdn4.telesco.pe/file/fixture.mp4')
            found=[j['goal']['score'] for j in self.data['jobs'] if matches_goal(clip,j,clip.timestamp+600)]
            self.assertEqual(found,[expected[p['post_id']]] if p['post_id'] in expected else [],p['post_id'])

    def test_alias_does_not_bypass_score_minute_or_team_checks(self):
        p=next(p for p in self.data['posts'] if p['post_id']==7336)
        clip=Clip('idmanvideo',7336,p['timestamp'],p['text'],'https://cdn4.telesco.pe/file/fixture.mp4')
        job=next(j for j in self.data['jobs'] if j['goal']['score']==[2,1])
        for text in [clip.text.replace('2 : 1','3 : 1'),clip.text.replace('62`','72`'),
                     clip.text.replace('Fənərbaxça','Başakşehir'),clip.text+' no goal',
                     clip.text+' 2:0']:
            self.assertFalse(matches_goal(dataclasses.replace(clip,text=text),job,clip.timestamp+600),text)
        for name in ['Fənərbaxça','Fenerbahçe','Fenerbahce']:
            self.assertTrue(named(norm(name),'Фенербахче'))
        self.assertFalse(named(norm('NotFenerbahce'),'Фенербахче'))

