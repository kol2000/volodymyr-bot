import unittest,io
from unittest.mock import patch
from datetime import datetime,timedelta
from decimal import Decimal
import xml.etree.ElementTree as ET
from chat_services import ChatServices,ServiceError,MOSCOW,service_request,get_data
class CurrencyFallbackTests(unittest.TestCase):
 def fixture(self,day=None,nominal='100'):
  day=day or datetime.now(MOSCOW).date()
  return ET.fromstring(f'<ValCurs Date="{day:%d.%m.%Y}"><Valute><CharCode>USD</CharCode><Nominal>1</Nominal><Value>80</Value></Valute><Valute><CharCode>KZT</CharCode><Nominal>{nominal}</Nominal><Value>16</Value></Valute></ValCurs>')
 def test_tenge_after_cbr_timeout_and_cache(self):
  c=ChatServices()
  with patch('chat_services.get_data',side_effect=[ServiceError('service_unavailable'),self.fixture()]) as fetch:
   answer=c.answer(service_request('1500000 тенге'))
   self.assertIn('240 000,00 RUB',answer);self.assertIn('3 000,00 USD',answer)
   self.assertIn('CBR-XML-Daily',answer)
   self.assertEqual(answer,c.answer(service_request('1500000 тенге')))
   self.assertEqual(fetch.call_count,2)
 def test_invalid_mirror_is_not_used(self):
  for xml in (self.fixture(datetime.now(MOSCOW).date()-timedelta(days=15)),self.fixture(datetime.now(MOSCOW).date()+timedelta(days=1)),self.fixture(nominal='0')):
   with self.subTest(xml=xml),patch('chat_services.get_data',side_effect=[ServiceError('service_unavailable'),xml,ServiceError('service_unavailable')]):
    with self.assertRaises(ServiceError):ChatServices().cbr()
 def test_second_mirror_after_invalid_first(self):
  with patch('chat_services.get_data',side_effect=[ServiceError('service_unavailable'),ET.fromstring('<invalid/>'),self.fixture()]):
   self.assertEqual(ChatServices().cbr()[0]['KZT'],Decimal('0.16'))
 def test_xml_timeout_uses_next_source_without_retry(self):
  with patch('urllib.request.urlopen',side_effect=TimeoutError()) as network:
   with self.assertRaises(ServiceError):get_data('https://example.invalid',xml=True)
   self.assertEqual(network.call_count,1);self.assertEqual(network.call_args.kwargs['timeout'],6)
