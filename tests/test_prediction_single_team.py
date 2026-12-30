import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch
import football_predictions as p
from live_football import MOSCOW,Match,select_matches

class SingleTeamTests(unittest.TestCase):
 def test_arsenal_first_try(self):
  match=Match('s365:124','Чемпионат Англии','Фулхэм','Арсенал',self.now+3600,'scheduled','',None,None,'https://soccer365.ru/games/124/')
  for phrase in ('бубус шо на арсенал?', 'Фулхем арсенал дай прогноз', 'что там на Арсенал сегодня?', 'чё на фулхем?', 'бубус дай прогноз на арсенал'):
   req=p.request(phrase,addressed=True,now=self.now)
   self.assertEqual(req['kind'],'football_prediction')
   expected=[match,self.match] if phrase=='чё на фулхем?' else [match]
   self.assertEqual(select_matches([match,self.match],req['filter']),expected)
   if phrase.startswith('Фулхем'):
    self.assertIn('фулхем',req['filter'].lower())
  for phrase in ('шо на арсенал?', 'бубус что на ужин?', 'бубус шо на арсенал говорят в прессе?'):
   self.assertIsNone(p.request(phrase,now=self.now))

 def setUp(self):
  self.now=datetime(2026,12,3,21,56,tzinfo=MOSCOW).timestamp()
  self.match=Match('s365:123','Чемпионат Англии','Тоттенхэм Хотспур','Фулхэм',self.now+3600,'scheduled','',None,None,'https://soccer365.ru/games/123/')
 def test_colloquial_request_and_aliases(self):
  for name in ('Тоттенхем','Тоттенхэм','Тотенхем','Тотенхэм'):
   req=p.request('бубус го прогноз на '+name,now=self.now)
   self.assertEqual(req['filter'].casefold(),name.casefold())
   self.assertEqual(select_matches([self.match],req['filter']),[self.match])
 def test_new_team_does_not_inherit_previous_pair(self):
  req=p.request('бубус го прогноз на тотенхем сегодня',context=dict(day='2026-12-02',filter='Рубин Зенит',match_id=None),now=self.now)
  self.assertNotIn('Зенит',req['filter']);self.assertTrue(req['explicit_day'])
 def test_whole_word_cleanup(self):
  req=p.request('бубус прогноз на Гоу Эхед Иглз',now=self.now)
  self.assertIn('Гоу',req['filter'])
 def test_request_reaches_strict_model(self):
  source=SimpleNamespace(prediction_matches=lambda day,q:select_matches([self.match],q))
  service=p.Predictions(SimpleNamespace(source=source),clock=lambda:self.now)
  record={'evidence':[{'snapshot_id':'synthetic'}]}
  with patch('forecast_service.build',return_value=record) as build,patch('forecast_service.register',side_effect=lambda r:r),patch('forecast_service.render',return_value='TEST FORECAST'):
   req=p.request('бубус го прогноз на тоттенхем',now=self.now)
   self.assertEqual(service.answer(req),'TEST FORECAST');build.assert_called_once()
   self.assertEqual(req['_context']['match_id'],self.match.id)
 def test_ambiguous_stays_ambiguous(self):
  source=SimpleNamespace(prediction_matches=lambda day,q:[self.match,self.match])
  service=p.Predictions(SimpleNamespace(source=source),clock=lambda:self.now)
  req=p.request('бубус го прогноз на тоттенхем',now=self.now)
  with patch('forecast_service.build') as build:
   self.assertIn('несколько матчей',service.answer(req));build.assert_not_called()

if __name__=='__main__':unittest.main()
