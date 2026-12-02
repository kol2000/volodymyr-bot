import unittest
from datetime import datetime
from live_football import football_request,MOSCOW
import test_bot as imported_fixture
NOW=datetime(2026,11,22,3,21,tzinfo=MOSCOW).timestamp()
class ScheduleLanguageTests(unittest.TestCase):
 def test_today_forms(self):
  for text in ('бубус, какой футбол сегодня?','какой сегодня футбол?','какие матчи сегодня?','какие сегодня футбольные матчи будут?','что по футболу сегодня?','шо сегодня по футболу?','расписание матчей сегодня','список футбольных матчей сегодня'):
   self.assertEqual(football_request(text,addressed=True,now=NOW),dict(kind='football',day='2026-11-22',filter=''),text)
 def test_date_and_league_preserved(self):
  for text in ('какие матчи завтра в ЛЧ?','что завтра по футболу в ЛЧ?'):
   self.assertEqual(football_request(text,addressed=True,now=NOW),dict(kind='football',day='2026-11-23',filter='ЛЧ'))
  self.assertEqual(football_request('расписание матчей 25.11',addressed=True,now=NOW)['day'],'2026-11-25')
 def test_other_subjects_and_unaddressed(self):
  for text in ('какая погода сегодня?','какой футбол лучше смотреть детям?','какой футбольный мяч купить?'):
   req=football_request(text,addressed=True,now=NOW)
   self.assertIsNone(req)
  self.assertIsNone(football_request('какие матчи сегодня?',now=NOW))
 def test_conflicting_dates(self):self.assertEqual(football_request('какие матчи сегодня и завтра?',addressed=True,now=NOW)['kind'],'football_invalid')
class ScheduleRoutingTests(unittest.TestCase):
 setUp=imported_fixture.BotTests.setUp
 tearDown=imported_fixture.BotTests.tearDown
 update=imported_fixture.BotTests.update
 def test_screenshot_uses_football_queue(self):
  self.store.set('chat_id',-100)
  self.bot.handle(self.update('бубус, какой футбол сегодня?',number=950))
  job=self.bot.utility_jobs.get_nowait()
  self.assertEqual(job['utility']['kind'],'football');self.assertEqual(job['utility']['filter'],'')
  self.assertTrue(self.bot.jobs.empty())
if __name__=='__main__':unittest.main()
