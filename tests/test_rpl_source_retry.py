import ssl
import unittest
import urllib.error
from unittest.mock import patch,MagicMock
import football_rpl_source_v1 as s

class RetryTests(unittest.TestCase):
 def test_only_transient_network_failures_allow_delayed_restart(self):
  for error in (TimeoutError(),ConnectionResetError(),urllib.error.URLError(TimeoutError()),urllib.error.HTTPError(s.URL,503,'test',{},None)):
   self.assertTrue(s.temporary_failure(error))
  for error in (ValueError('score conflict'),RuntimeError('invalid data'),PermissionError(),urllib.error.HTTPError(s.URL,403,'test',{},None),urllib.error.URLError(ssl.SSLCertVerificationError())):
   self.assertFalse(s.temporary_failure(error))
 def response(self):
  response=MagicMock();response.__enter__.return_value=response
  response.status=200;response.read.return_value=b'<p>RPL</p>'
  return response
 def test_handshake_timeout_recovers(self):
  with patch.object(s.urllib.request,'urlopen',side_effect=[urllib.error.URLError(TimeoutError('handshake')),self.response()]) as get,patch.object(s.time,'sleep') as sleep:
   self.assertEqual(s.fetch(),['RPL']);self.assertEqual(get.call_count,2);sleep.assert_called_once_with(3)
   self.assertEqual(get.call_args.kwargs['timeout'],15)
 def test_repeated_timeout_remains_failure(self):
  with patch.object(s.urllib.request,'urlopen',side_effect=TimeoutError()) as get,patch.object(s.time,'sleep') as sleep:
   with self.assertRaises(TimeoutError):s.fetch()
   self.assertEqual(get.call_count,3);self.assertEqual([x.args[0] for x in sleep.call_args_list],[3,6])
 def test_temporary_http_statuses_retry(self):
  for code in (408,429,500,502,503,504):
   with self.subTest(code=code),patch.object(s.urllib.request,'urlopen',side_effect=[urllib.error.HTTPError(s.URL,code,'test',{},None),self.response()]),patch.object(s.time,'sleep'):
    self.assertEqual(s.fetch(),['RPL'])
 def test_permanent_http_and_certificate_not_retried(self):
  for error in [urllib.error.HTTPError(s.URL,403,'test',{},None),urllib.error.HTTPError(s.URL,404,'test',{},None),urllib.error.URLError(ssl.SSLCertVerificationError('bad certificate'))]:
   with patch.object(s.urllib.request,'urlopen',side_effect=error) as get,patch.object(s.time,'sleep') as sleep:
    with self.assertRaises(urllib.error.URLError):s.fetch()
    self.assertEqual(get.call_count,1);sleep.assert_not_called()
 def test_validation_failure_not_retried(self):
  with patch.object(s.urllib.request,'urlopen',return_value=self.response()) as get,patch.object(s.TextParser,'feed',side_effect=ValueError('bad data')),patch.object(s.time,'sleep') as sleep:
   with self.assertRaises(ValueError):s.fetch()
   self.assertEqual(get.call_count,1);sleep.assert_not_called()

if __name__=='__main__':unittest.main()
