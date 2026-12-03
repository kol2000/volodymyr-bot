import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
import rpl_source_route as r

class RouteTests(unittest.TestCase):
 def test_dns_rejects_private(self):
  with patch.object(r.socket,'getaddrinfo',return_value=[(0,0,0,'',('127.0.0.1',443))]):
   with self.assertRaises(ValueError):r.addresses()
 def exercise(self,fail=False,conflict=False):
  with tempfile.TemporaryDirectory() as tmp:
   response=MagicMock();response.__enter__.return_value=response
   response.status=200;response.url='https://rplstat.ru/kalendar/';response.read.return_value=b'<html>calendar</html>'
   calls=[]
   def run(*args):
    calls.append(args)
    if args[0]=='-j':return json.dumps([dict(gateway='192.168.1.99',dev='ens18')]) if conflict else '[]'
    return ''
   with patch.object(r,'STATE',Path(tmp)/'state.json'),patch.object(r,'addresses',return_value=['188.225.23.151']),patch.object(r,'run',side_effect=run),patch.object(r.urllib.request,'urlopen',side_effect=TimeoutError() if fail else None,return_value=response):
    if fail or conflict:
     with self.assertRaises((TimeoutError,RuntimeError)):r.apply()
     self.assertFalse(r.STATE.exists())
    else:
     r.apply();self.assertEqual(json.loads(r.STATE.read_text()),['188.225.23.151'])
   return calls
 def test_success_only_single_host(self):
  calls=self.exercise();self.assertIn(('route','add','188.225.23.151/32','via','192.168.1.1','dev','ens18'),calls)
  self.assertFalse(any('default' in c for c in calls))
 def test_probe_failure_rolls_back(self):
  calls=self.exercise(fail=True);self.assertTrue(any(c[:2]==('route','del') for c in calls))
 def test_conflicting_existing_route_untouched(self):
  calls=self.exercise(conflict=True);self.assertFalse(any(c[0]=='route' for c in calls))

if __name__=='__main__':unittest.main()
