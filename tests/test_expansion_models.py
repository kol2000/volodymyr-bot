import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

import football_expansion_data as data
import football_expansion_model as model
import football_forecast_router as router
import forecast_service as journal


class ExpansionTests(unittest.TestCase):
    def row(self, i=0, kind='UEL'):
        return dict(family=kind, date=(datetime(2020,1,1)+timedelta(days=i)).date().isoformat(),
                    home='Рома',away='Порту',score=[i%4, i%3],neutral=False,
                    source_id=str(i),source={},score_basis='explicit_FT_period_2')

    def test_explicit_ft_only(self):
        event=dict(id='1',date='2024-01-01T10:00Z',competitions=[dict(status=dict(period=2,type=dict(name='STATUS_FULL_TIME')),
            competitors=[dict(homeAway=k,score=str(n),team=dict(displayName=t)) for k,n,t in [('home',0,'A'),('away',0,'B')]])])
        self.assertEqual(data.espn_rows({'events':[event]},'UEL',{})[0]['score'],[0,0])
        for status in ['STATUS_FINAL_AET','STATUS_FINAL_PEN','STATUS_ABANDONED','STATUS_SCHEDULED']:
            event['competitions'][0]['status']['type']['name']=status
            self.assertEqual(data.espn_rows({'events':[event]},'UEL',{}),[])

    def test_report_date_not_archive_url(self):
        s='<title>Отчет о матче Ростов - ЦСКА, 1 июня 2025, Кубок России 2024/25 на ФНК</title>Суперфинал Ростов - ЦСКА - 0:0 (0:0) Серия пенальти - 3:4'
        r=data.cup_report_row(s,{'url':'https://football.kulichki.net/ruscup/2027/matches/final.htm'})[0]
        self.assertEqual(r['date'],'2025-06-01');self.assertEqual(r['score'],[0,0]);self.assertTrue(r['neutral'])
        self.assertEqual(data.cup_report_row(s.replace('1 июня 2025','1 июня 2021'),{'url':'x'}),[])

    def test_aliases_exact(self):
        for a,b,k in [('Порту','FC Porto','UEL'),('Лион','Lyon','UEL'),('Ирландия','Republic of Ireland','NATIONAL'),('ЦСКА Москва','ЦСКА','CUP')]:
            self.assertEqual(model.team(a,k),model.team(b,k))
        for a,b,k in [('Ирландия','Северная Ирландия','NATIONAL'),('Конго','ДР Конго','NATIONAL'),('Динамо Москва','Динамо Киев','CUP'),('Париж','ПСЖ','UEL')]:
            self.assertNotEqual(model.team(a,k),model.team(b,k))

    def test_cutoff_and_conflict(self):
        r=self.row()
        self.assertEqual(model.prepared([r],'UEL',r['date']),[])
        with self.assertRaisesRegex(ValueError,'conflict'):
            model.prepared([r,dict(r,score=[9,0])],'UEL','2026-01-01')

    def test_holdout_cannot_select(self):
        rows=model.prepared([self.row(i) for i in range(120)],'UEL','2026-01-01')
        a=model.experiment(rows)
        changed=[dict(r,score=[9,0]) if r['date']>=a['holdout_start'] else r for r in rows]
        b=model.experiment(changed)
        self.assertEqual(a['selected'],b['selected'])
        self.assertEqual(a['metrics']['validation'],b['metrics']['validation'])
        self.assertNotEqual(a['metrics']['holdout'],b['metrics']['holdout'])

    def test_same_day_rating_updates(self):
        rows=model.prepared([self.row(i) for i in range(3)],'UEL','2026-01-01')
        rows=[dict(r,date='2020-01-01') for r in rows]
        a=model.State();b=model.State();a.update_day(rows);b.update_day(list(reversed(rows)))
        self.assertEqual(dict(a.rating[40]),dict(b.rating[40]))

    def bundle(self, root, now):
        rows=[self.row(i,k) for k in model.FAMILIES for i in range(120)]
        raw=data.encoded(dict(rows=rows,checked=now.isoformat()));key=hashlib.sha256(raw).hexdigest()
        data.immutable(root/'snapshots'/(key+'.json'),raw);(root/'latest').write_text(key)
        selection=dict(algorithm_sha256=model.algorithm_hash(),before='2026-01-01',families={k:dict(selected='elo40') for k in model.FAMILIES})
        raw=data.encoded(selection);key=hashlib.sha256(raw).hexdigest()
        data.immutable(root/'research'/(key+'.json'),raw);(root/'selection').write_text(key)

    def match(self,competition, now):
        return SimpleNamespace(id='s365:123',home='Рома',away='Порту',competition=competition,kickoff=now.timestamp()+86400,status='scheduled',url='https://soccer365.ru/games/123/')

    def test_build_route_render_and_journal_all_three(self):
        now=datetime(2026,12,2,tzinfo=timezone.utc)
        with TemporaryDirectory() as temp, patch('forecast_service.time.time',return_value=now.timestamp()):
            root=Path(temp);self.bundle(root,now)
            for competition, family in [('Лига Европы УЕФА','UEL-Math-v1'),('Кубок России','RussianCup-Math-v1'),('Лига наций УЕФА','National-Math-v1')]:
                match=self.match(competition,now)
                value=model.calculate_match(match,now,root)
                self.assertEqual(value['model'],family)
                p=list(value['probabilities'].values())
                self.assertEqual(model.outcome(tuple(value['score'])),max(range(3),key=lambda i:p[i]))
                with patch.object(model,'calculate_match',return_value=value):
                    record=journal.build(SimpleNamespace(clock=lambda:now.timestamp()),match,Mock(side_effect=AssertionError('LLM used')))
                self.assertEqual(journal.model_family(record),family)
                self.assertIn('<i>',str(journal.render(record)))
                saved=journal.register(record,root/family)
                self.assertEqual(journal.register(dict(record,score=[8,0]),root/family),saved)

    def test_stale_and_changed_selection_rejected(self):
        now=datetime(2026,12,2,tzinfo=timezone.utc)
        with TemporaryDirectory() as temp:
            root=Path(temp);self.bundle(root,now-timedelta(days=8))
            with self.assertRaisesRegex(ValueError,'overdue'):model.calculate_match(self.match('Кубок России',now),now,root)
        with TemporaryDirectory() as temp:
            root=Path(temp);self.bundle(root,now)
            p=root/'research'/((root/'selection').read_text()+'.json');p.write_text('{}')
            with self.assertRaisesRegex(ValueError,'checksum'):model.calculate_match(self.match('Кубок России',now),now,root)

    def test_no_model_fallback_for_new_families(self):
        now=datetime(2026,12,2,tzinfo=timezone.utc)
        for competition in ['Кубок России','Лига Европы УЕФА','Товарищеские матчи (сборные)']:
            with patch.object(model,'calculate_match',side_effect=ValueError('bad data')):
                with self.assertRaises(ValueError):
                    journal.build(SimpleNamespace(clock=lambda:now.timestamp()),self.match(competition,now),Mock(side_effect=AssertionError('LLM used')))

    def test_categories(self):
        for competition in ['Чемпионат Европы U21','Кубок России женщины','Клубный чемпионат мира']:
            self.assertIsNone(model.family(competition))
        self.assertEqual(router.family_for_competition('Чемпионат Германии'),'V8')
        self.assertEqual(router.family_for_competition('Лига чемпионов УЕФА'),'UCL-Poisson12-or-Elo')

    def test_soccer365_short_hapoel_name(self):
        import soccer365_football as soccer
        page='<div id="game_events"><div class="live_game_ht">Хапоэль Б-Ш</div><div class="live_game_at">Ювентус</div><div class="live_game_goal">-</div><div class="live_game_goal">-</div><div class="live_game_status">Матч не начался</div></div><script>var game_id = 2550946; var game_start = 2000000000;</script>'
        selected=dict(id='s365:2550946',home='Хапоэль Беэр-Шева',away='Ювентус',competition='Лига Европы УЕФА',url='https://soccer365.ru/games/2550946/')
        self.assertEqual(soccer.broadcast(page,selected).home,selected['home'])
        from live_football import FootballError
        with self.assertRaises(FootballError):soccer.broadcast(page,dict(selected,home='Хапоэль Тель-Авив'))

    def test_immutable_source(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)/'raw';data.immutable(path,b'a');data.immutable(path,b'a')
            with self.assertRaises(ValueError):data.immutable(path,b'b')


if __name__=='__main__':unittest.main()
