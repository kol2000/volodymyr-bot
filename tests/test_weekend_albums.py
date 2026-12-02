import unittest,time
from attach_match_album import candidates,final_card,unique_selections,confirm_caption
class AlbumWeekend(unittest.TestCase):
 def test_combined_final(self):
  self.assertTrue(final_card('⚽ Счет изменился · 🏁 Матч завершён\nДженоа — Милан'))
  self.assertFalse(final_card('⚽ Матчи дня\n🏁 Матч завершён'))
 def test_duplicate_sources_one_final(self):
  now=time.time();row=dict(id='fnk:1',home='Интер',away='Комо',kickoff=now-9000,status='finished',home_score=2,away_score=0,competition='Чемпионат Италии')
  selected=[dict(row,id='s365:1'),row]
  options=candidates(selected,[(1,now-1000,'🏁 Матч завершён\nИнтер — Комо · 2:0')],[dict(source='idmanvideo/7698',text='İnter 2:0 Komo',stamp=now-2000)],now)
  self.assertEqual(len(options),1)
  self.assertEqual(unique_selections(selected)[0]['id'],'fnk:1')
 def test_dortmund_alias(self):
  confirm_caption('Borussiya Dortmund 2:1 Elvesburq','Боруссия Д','Эльферсберг',(2,1))
 def test_two_albums_remain_ambiguous(self):
  now=time.time();row=dict(id='fnk:1',home='Интер',away='Комо',kickoff=now-9000,status='finished',home_score=2,away_score=0,competition='Чемпионат Италии')
  albums=[dict(source='idmanvideo/'+str(p),text='İnter 2:0 Komo',stamp=now-2000) for p in (1,2)]
  self.assertEqual(candidates([row],[(1,now-1000,'🏁 Матч завершён\nИнтер — Комо · 2:0')],albums,now),[])

 def test_combined_card_queue_guard(self):
  from unittest.mock import Mock,patch
  import attach_match_album as module
  db=Mock();db.execute.return_value.fetchone.return_value=('cancelled',)
  with patch('attach_goal_video.setting',return_value=1),patch.object(module,'check_target',return_value=1) as check:
   module.check_album_target(db,4,'⚽ Счет изменился · 🏁 Матч завершён\nДженоа — Милан')
   self.assertEqual(check.call_args.kwargs['expected_status'],'cancelled')
   db.execute.return_value.fetchone.return_value=('uncertain',)
   module.check_album_target(db,4,'🏁 Матч завершён')
   self.assertIsNone(check.call_args.kwargs['expected_status'])
