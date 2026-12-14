import unittest
from unittest.mock import patch
from urllib.error import URLError, HTTPError
import espn_finals as espn
import forecast_cycle as cycle
import football_europe_seriea_season_v1 as serie
from live_football import FootballError


class Friendly(unittest.TestCase):
    def setUp(self):
        self.record=dict(kind='national',competition='Товарищеские матчи (сборные)',
                         match_id='s365:2574043',home='США',away='Ямайка',kickoff=1797193800)
        sides=[dict(homeAway=k,team=dict(id=i,displayName=n),score=s)
               for k,i,n,s in [('home','660','United States','4'),('away','1038','Jamaica','0')]]
        details=[dict(team=dict(id='660'),clock=dict(displayValue=t),scoreValue=1,scoringPlay=True,
                      shootout=False,athletesInvolved=[dict(displayName='Player')])
                 for t in ("28'","54'","76'","90'+1'")]
        self.fixture=dict(competitors=sides,details=details)
        self.event=dict(id='401930977',date='2026-12-13T20:30Z',competitions=[self.fixture],
                        status=dict(period=2,type=dict(name='STATUS_FULL_TIME',state='post',completed=True)))

    def lookup(self):
        def fetch(slug,day):
            self.assertEqual((slug,day),('fifa.friendly','20261213'))
            return dict(leagues=[dict(slug=slug)],events=[self.event])
        return espn.final(self.record,fetch)

    def test_complete(self):
        match=self.lookup()
        self.assertEqual(match.goals[-1].minute,'90+1′')
        self.assertEqual(match.goals[-1].score,(4,0))
        with patch.object(espn,'final',return_value=match),patch.object(cycle,'primary_result') as primary:
            self.assertEqual(cycle.fetch_result(self.record),match)
            primary.assert_not_called()

    def test_reject_extra_time_and_missing(self):
        self.event['status']['period']=4
        with self.assertRaises(FootballError):self.lookup()
        self.event['status']['period']=2
        self.fixture['details'].pop()
        with self.assertRaises(FootballError):self.lookup()

    def test_changed_time_and_wrong_side(self):
        self.record['kickoff']+=60
        with self.assertRaises(FootballError):self.lookup()
        self.record['kickoff']-=60
        self.fixture['details'][0]['team']['id']='1038'
        with self.assertRaises(FootballError):self.lookup()


class Calendar(unittest.TestCase):
    @patch('calendar_retry.time.sleep')
    def test_retry_only_failed_laliga_page(self,sleep):
        import football_europe_laliga_season_v1 as liga
        offsets=[]
        def page(key,offset):
            offsets.append(offset)
            if offsets==[0,100]:
                raise HTTPError('url',502,'',{},None)
            return dict(total=380,matches=[dict(id=i) for i in range(offset,min(offset+100,380))])
        with patch.object(liga,'get_key',return_value='test'),patch.object(liga,'fetch_page',page):
            self.assertEqual(len(liga.download()[1]),380)
        self.assertEqual(offsets,[0,100,100,200,300])
        sleep.assert_called_once_with(3)

    @patch('calendar_retry.time.sleep')
    def test_temporary_timeout(self,sleep):
        with patch.object(serie,'_download_once',side_effect=[URLError(TimeoutError()),b'ok']):
            self.assertEqual(serie.download(),b'ok')
        sleep.assert_called_once_with(3)

    @patch('calendar_retry.time.sleep')
    def test_bounded_and_no_retry_on_invalid(self,sleep):
        for error,num in [(TimeoutError(),3),(ValueError(),1),(HTTPError('url',403,'',{},None),1)]:
            with patch.object(serie,'_download_once',side_effect=error) as call:
                with self.assertRaises(type(error)):serie.download()
                self.assertEqual(call.call_count,num)
