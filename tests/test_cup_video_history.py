import copy
import json
import unittest
from pathlib import Path
from dataclasses import replace
from goal_videos import Clip,goal_match_reason,domestic_broadcast


class CupVideoTests(unittest.TestCase):
    def setUp(self):
        self.data=json.loads((Path(__file__).parent/'fixtures/matchpremier_cup_20261027.json').read_text(encoding='utf-8'))
        self.jobs=sorted(self.data['jobs'],key=lambda j:sum(j['goal']['score']))
        self.clips=[Clip('matchpremier',p['post_id'],p['timestamp'],p['text'],'https://cdn1.telesco.pe/file/test.mp4') for p in self.data['posts']]
        self.clip=next(c for c in self.clips if c.post_id==30179)

    def test_real_first_goal_matches_only_its_card(self):
        self.assertEqual(goal_match_reason(self.clip,self.jobs[0],self.clip.timestamp+60),'')
        self.assertNotEqual(goal_match_reason(self.clip,self.jobs[1],self.jobs[1]['created']+60),'')

    def test_neighbouring_posts_are_not_this_goal(self):
        for clip in self.clips:
            matches=[j['goal']['score'] for j in self.jobs if not goal_match_reason(clip,j,max(clip.timestamp,self.jobs[-1]['created'])+60)]
            self.assertEqual(matches,{30179:[[1,0]],30180:[[2,0]]}.get(clip.post_id,[]),clip.post_id)

    def test_brace_requires_two_confirmed_goals_same_player(self):
        clip=next(c for c in self.clips if c.post_id==30180)
        self.assertEqual(goal_match_reason(clip,self.jobs[1],clip.timestamp+60),'')
        for change in ('player','half','negative','future','missing_path','third'):
            job=copy.deepcopy(self.jobs[1]); altered=clip
            if change=='player': job['match_goals'][0]['player']='Другой Игрок'
            if change=='half': altered=replace(clip,text=clip.text.replace('первом','втором'))
            if change=='negative': altered=replace(clip,text='Воробьёв не оформил дубль в первом тайме')
            if change=='future': altered=replace(clip,text='Воробьёв может оформить дубль в первом тайме')
            if change=='missing_path': job['match_goals']=job['match_goals'][1:]
            if change=='third':
                third=copy.deepcopy(job['goal']); third.update(score=[3,0],minute='44′')
                job['goal']=third; job['match_goals'].append(third); job['match_score']=[3,0]
            with self.subTest(change=change):
                self.assertNotEqual(goal_match_reason(altered,job,clip.timestamp+60),'')

    def test_cup_and_supercup_but_not_first_league(self):
        for title in ['Кубок России. Путь РПЛ','Кубок России. Путь регионов','Суперкубок России','Премьер-лига']:
            self.assertTrue(domestic_broadcast(title))
        for title in ['Первая лига, 15-й тур','Чемпионат Англии','Кубок Англии']:
            self.assertFalse(domestic_broadcast(title))

    def test_career_first_does_not_mean_first_match_goal(self):
        job=copy.deepcopy(self.jobs[1])
        clip=replace(self.clip,timestamp=job['created']+40)
        self.assertEqual(goal_match_reason(clip,job,clip.timestamp+60),'')

    def test_negative_and_wrong_identity_remain_rejected(self):
        for text in ['Воробьёв не забил за Краснодар','Воробьёв почти забил за Краснодар',
                     'Воробьёв забил за Краснодар год назад','Игрок забил за Краснодар',
                     'Воробьёв забил за Зенит','Воробьёв забил за Краснодар. Офсайд']:
            self.assertNotEqual(goal_match_reason(replace(self.clip,text=text),self.jobs[0],self.clip.timestamp+60),'',text)
