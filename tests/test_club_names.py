import dataclasses
import json
import unittest
from football_club_names import DATA, build_index, variants
from goal_videos import Clip, CL_CLUB_NAMES, named, norm, goal_match_reason


class ClubNamesTests(unittest.TestCase):
    def test_all_champions_league_clubs(self):
        self.assertEqual(len(CL_CLUB_NAMES),36)
        for names in CL_CLUB_NAMES:
            for name in names:
                with self.subTest(club=names[0],caption=name):
                    self.assertTrue(named(norm(name),names[0]))
            for other in CL_CLUB_NAMES:
                if other is not names:
                    self.assertFalse(named(norm(other[0]),names[0]))

    def test_real_shakhtar_clip_and_rejections(self):
        clip=Clip('idmanvideo',7548,1793734734,
            'Çempionlar Liqası əsas mərhələsi Şaxtyor 0:1 Sportinq @idmanvideo','')
        job=dict(home='Шахтёр',away='Спортинг Лиссабон',kickoff=1793727900,
            created=1793732518,goal=dict(score=[0,1],minute='59′',player='Исса Думбия'))
        self.assertEqual(goal_match_reason(clip,job,clip.timestamp+60),'')
        for text in ['Şaxtyor 1:0 Sportinq','Şaxtyor 0:1 Porto',
                     'Şaxtyor 0:1 Sportinq ❌ Qol ofsayd səbəbilə ləğv olunur']:
            self.assertTrue(goal_match_reason(dataclasses.replace(clip,text=text),job,clip.timestamp+60))
        self.assertEqual(goal_match_reason(dataclasses.replace(clip,timestamp=job['created']-601),job,clip.timestamp+60),'publication_before_window')

    def test_dictionary_club_identity_and_collisions(self):
        rows=[dict(id=1,ru='Динамо (футбольный клуб, Москва)',az='Dinamo Moskva FK'),
              dict(id=2,ru='Динамо (футбольный клуб, Киев)',az='Dinamo Kiyev FK')]
        i=build_index(rows,norm)
        self.assertNotIn(norm('Динамо'),i)
        self.assertIn(norm('Dinamo Moskva'),i[norm('Динамо Москва')])
        self.assertNotIn(norm('Dinamo Kiyev'),i[norm('Динамо Москва')])
        rows.append(dict(id=3,ru='Другой клуб',az='Dinamo Moskva FK'))
        self.assertNotIn(norm('Dinamo Moskva'),build_index(rows,norm))

    def test_published_dictionary(self):
        rows=json.loads(DATA.read_text(encoding='utf-8'))['clubs']
        self.assertGreater(len(rows),300)
        self.assertEqual(len(rows),len({row['id'] for row in rows}))
        i=build_index(rows,norm)
        for row in rows:
            for name in variants(row):
                if norm(name) in i:
                    self.assertTrue(named(norm(row['az']),name),row)


if __name__=='__main__':unittest.main()
