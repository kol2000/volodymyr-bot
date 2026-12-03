"""Synthetic DOM only; run explicitly in the collector's venv. No website requests."""
import os,unittest
import pinnacle_collector as p

@unittest.skipUnless(os.environ.get('BUBUS_TEST_BROWSER')=='1','Browser test requires collector venv')
class BrowserDOMTests(unittest.TestCase):
 def test_nearest_date_and_visible_decimal_not_aria(self):
  os.environ.setdefault('PLAYWRIGHT_NODEJS_PATH',str(p.ROOT/'state/youtube_monitor/bin/node'))
  os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH',str(p.ROOT/'state/pinnacle-browsers'))
  from playwright.sync_api import sync_playwright
  def row(number):
   return '<div><a href="'+p.BASE+'/en/soccer/russia-premier-league/spartak-vs-dynamo/'+str(number)+'/">Spartak Moscow (Match)<br>Dynamo Moscow (Match)<br>17:00</a><div data-test-id="moneyline">'+''.join('<div><button aria-label="Money Line -110">'+price+'</button></div>' for price in ['1.900','3.800','4.200'])+'</div></div>'
  with sync_playwright() as pw:
   browser=pw.firefox.launch(headless=True)
   try:
    page=browser.new_page()
    page.set_content('<div><div data-test-id="Events.DateBar">TODAY</div>'+row(1)+'<div data-test-id="Events.DateBar">TOMORROW</div>'+row(2)+'<div data-test-id="Events.DateBar">SUN, DEC 06, 2026</div>'+row(3)+'</div>')
    data=page.locator('[data-test-id="moneyline"]').evaluate_all(p.EXTRACT)
    self.assertEqual([r['date'] for r in data],['TODAY','TOMORROW','SUN, DEC 06, 2026'])
    self.assertEqual(data[0]['moneyline'][0]['text'],'1.900')
   finally:browser.close()

if __name__=='__main__':unittest.main()
