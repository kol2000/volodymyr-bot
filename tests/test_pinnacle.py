import copy,json,tempfile,unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import pinnacle_collector as collector
import bet_recommendations as bets

NOW=datetime(2026,12,4,10,tzinfo=collector.MSK).timestamp()

class ParserTests(unittest.TestCase):
 def row(self):
  return dict(text='Spartak Moscow (Match)\nDynamo Moscow (Match)\n17:00',date='Tomorrow',
   url=collector.BASE+'/en/soccer/russia-premier-league/spartak-moscow-vs-dynamo-moscow/123/',
   moneyline=[dict(text=str(v),disabled=False) for v in (1.9,3.8,4.2)],
   totals=[dict(text='2.5\n'+str(v),disabled=False) for v in (1.9,2.0)])
 def parse(self,row):return collector.parse(row,'russia-premier-league',NOW)
 def test_group_date_and_decimal(self):
  r=self.parse(self.row());self.assertEqual(r['home'],'Spartak Moscow')
  self.assertEqual(datetime.fromtimestamp(r['kickoff'],collector.MSK).isoformat(),'2026-12-05T17:00:00+03:00')
  self.assertEqual(r['markets']['home'],1.9);self.assertEqual(r['markets']['under_2.5'],2.0)
 def test_dates(self):
  self.assertEqual(collector.kickoff('12/5/2026 17:00',NOW),collector.kickoff('Tomorrow 17:00',NOW))
  self.assertEqual(collector.kickoff('SAT, DEC 05, 2026 17:00',NOW),collector.kickoff('TOMORROW 17:00',NOW))
  row=self.row();row['text']=row['text'].replace('17:00','Today 17:00')
  self.assertIsNotNone(self.parse(row))
  row=self.row();row['date']='TODAY\n(1)';self.assertIsNotNone(self.parse(row))
 def test_no_guessing_date(self):
  row=self.row();row.pop('date');self.assertIsNone(self.parse(row))
 def test_header_foreign_and_live_excluded(self):
  self.assertIsNone(self.parse({'url':None}))
  for field,value in [('url','https://evil.example/123/'),('date','Today')]:
   row=self.row();row[field]=value
   if field=='date':row['text']=row['text'].replace('17:00','09:00')
   self.assertIsNone(self.parse(row))
 def test_disabled_and_american_excluded(self):
  row=self.row();row['moneyline'][0]['disabled']=True;self.assertIsNone(self.parse(row))
  row=self.row();row['moneyline'][0]['text']='-110';self.assertIsNone(self.parse(row))
 def test_quarter_and_integer_totals_excluded(self):
  for line in ('2.25','2.75','3'):
   row=self.row()
   for b in row['totals']:b['text']=b['text'].replace('2.5',line)
   self.assertEqual(set(self.parse(row)['markets']),{'home','draw','away'})
 def test_non_match_and_wrong_league_excluded(self):
  row=self.row();row['text']=row['text'].replace('(Match)','(Corners)');self.assertIsNone(self.parse(row))
  self.assertIsNone(collector.parse(self.row(),'russia-cup',NOW))
 def test_league_scope(self):
  for name in ('uefa-nations-league-a','russia-cup'):self.assertTrue(collector.eligible(name))
  for name in ('international-friendlies-women','international-friendlies-u21','england-championship'):self.assertFalse(collector.eligible(name))

class DecisionTests(unittest.TestCase):
 def setUp(self):
  self.record=dict(method='rpl_ensemble50',kind='rpl',competition='Премьер-лига России',home='Спартак Москва',away='Динамо Москва',kickoff=NOW+86400,probabilities=[.65,.2,.15],over={})
  self.row=dict(home='Spartak Moscow',away='Dynamo Moscow',kickoff=NOW+86400,checked=NOW,league='russia-premier-league',period='90_minutes',url=collector.BASE+'/en/soccer/russia-premier-league/spartak-vs-dynamo/123/',markets=dict(home=1.9,draw=3.8,away=4.2))
  self.book=dict(schema=1,matches=[self.row])
 def result(self):return bets.decide(self.record,self.book,NOW)
 def test_verified_pick_and_render(self):
  d=self.result();self.assertEqual(d['status'],'pick');self.assertEqual(d['market'],'home')
  text=bets.render(d);self.assertIn('1.900',text);self.assertIn('Pinnacle',text);self.assertIn('<b>',text)
 def test_no_value_skip(self):
  self.record['probabilities']=[.5,.25,.25];self.assertEqual(self.result()['status'],'skip')
 def test_stale_future_or_unknown(self):
  for stamp in (NOW-601,NOW+6):
   self.row['checked']=stamp;self.assertEqual(self.result()['status'],'skip')
  self.row['checked']=NOW;self.row['home']='Unknown Town';self.assertEqual(self.result()['status'],'skip')
 def test_reverse_duplicate_wrong_time(self):
  self.row['home'],self.row['away']=self.row['away'],self.row['home'];self.assertEqual(self.result()['status'],'skip')
  self.setUp();self.book['matches'].append(copy.deepcopy(self.row));self.assertEqual(self.result()['status'],'skip')
  self.setUp();self.row['kickoff']+=120;self.assertEqual(self.result()['status'],'skip')
 def test_wrong_competition_and_period(self):
  self.row['league']='russia-cup';self.assertEqual(self.result()['status'],'skip')
  self.setUp();self.row['period']='first_half';self.assertEqual(self.result()['status'],'skip')
 def test_no_llm_missing_line_and_invalid_probabilities(self):
  self.record['method']='model_estimate';self.assertEqual(self.result()['status'],'skip')
  self.setUp();self.assertEqual(bets.decide(self.record,None,NOW)['status'],'skip')
  self.record['probabilities']=[float('nan'),.2,.15];self.assertEqual(self.result()['status'],'skip')
 def test_delay_and_already_started(self):
  self.record['data_delay_days']=1;self.assertEqual(self.result()['status'],'skip')
  self.setUp();self.record['kickoff']=NOW;self.assertEqual(self.result()['status'],'skip')
 def test_totals_and_corrupt_odds(self):
  self.record.update(probabilities=[.5,.25,.25],over={'2.5':.66})
  self.row['markets'].update(over_2_5=10,**{'over_2.5':1.9,'under_2.5':2.0})
  self.assertEqual(self.result()['market'],'over_2.5')
  self.row['markets']['over_2.5']=float('nan');self.assertEqual(self.result()['status'],'skip')
 def test_nations_competition_not_interchangeable(self):
  r=dict(kind='national',competition='Лига наций УЕФА')
  self.assertTrue(bets.competition(r,'uefa-nations-league-a'))
  self.assertFalse(bets.competition(r,'international-friendlies'))
 def test_dynamo_not_ambiguous(self):
  self.assertFalse(bets.same_team('Динамо Москва','Dynamo Kyiv'))
  self.assertFalse(bets.same_team('Динамо Махачкала','Dynamo Moscow'))
  for ru,en in [('ПСЖ','Paris Saint-Germain'),('Родина','Rodina Moscow'),('Ипсвич Таун','Ipswich Town'),('Халл Сити','Hull City')]:
   self.assertTrue(bets.same_team(ru,en),(ru,en))
 def test_render_integration_does_not_change_forecast(self):
  from tests.test_forecast_service import ForecastTests
  import forecast_service
  record=ForecastTests().forecast();before=copy.deepcopy(record)
  with tempfile.TemporaryDirectory() as temp,patch.object(bets,'STATE',Path(temp)):
   original=forecast_service.render(record)
   (Path(temp)/'enabled.json').write_text('{}')
   updated=forecast_service.render(record)
   self.assertTrue(updated.startswith(original));self.assertIn('Матч лучше пропустить',updated)
   self.assertEqual(record,before)
 def test_feature_switch_and_fail_closed(self):
  with tempfile.TemporaryDirectory() as temp,patch.object(bets,'STATE',Path(temp)):
   self.assertEqual(bets.append(self.record,'original'),'original')
   (Path(temp)/'enabled.json').write_text('{}')
   self.assertIn('Матч лучше пропустить',bets.append(self.record,'original'))
   (Path(temp)/'latest.json').write_text('{broken')
   self.assertIn('Матч лучше пропустить',bets.append(self.record,'original'))

if __name__=='__main__':unittest.main()
