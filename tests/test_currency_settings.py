import copy
import unittest
from chat_services import amounts_in, service_request
from currency_settings import DEFAULT_CURRENCIES, validate_currencies
import test_admin_panel as imported_fixture

class CurrencySettingsTests(imported_fixture.PanelTests):
    def test_live_saved_preferences_and_defaults(self):
        before=self.adapter.read()
        self.assertEqual(before['settings']['currencies'],DEFAULT_CURRENCIES)
        prefs=copy.deepcopy(DEFAULT_CURRENCIES)
        prefs['BTC']['aliases']=['биткоин','биток']
        prefs['EUR']['enabled']=False
        saved=self.adapter.save({'currencies':prefs},before['revision'])
        loaded=saved['settings']['currencies']
        self.assertEqual(service_request('0,25 БИТКОИН',currency_settings=loaded)['amounts'],[{'amount':'0.25','unit':'BTC'}])
        for s in ['116 EUR','€116','116 евро']:
            self.assertIsNone(service_request(s,currency_settings=loaded))
        self.assertEqual(amounts_in('116 EUR'),[{'amount':'116','unit':'EUR'}])
        self.assertEqual(amounts_in('100 USD и 2 битка',loaded),[{'amount':'100','unit':'USD'}])

    def test_alias_conflicts_and_validation_atomic(self):
        for alias in ['eur','евро','доллар','ETH','рублей','грн','a.*','<script>','',123]:
            p=copy.deepcopy(DEFAULT_CURRENCIES);p['BTC']['aliases']=[alias]
            with self.assertRaises(ValueError):validate_currencies(p)
        p=copy.deepcopy(DEFAULT_CURRENCIES);p['BTC']['aliases']=['монета'];p['ETH']['aliases']=['монета']
        first=self.adapter.read()
        with self.assertRaises(ValueError):self.adapter.save({'automatic':True,'currencies':p},first['revision'])
        self.assertEqual(self.adapter.read(),first)

    def test_boundaries_and_disabled_aliases(self):
        p=copy.deepcopy(DEFAULT_CURRENCIES);p['ETH']['aliases']=['эфир','ether coin']
        p=validate_currencies(p)
        self.assertEqual(amounts_in('2 ETHER   COIN',p),[{'amount':'2','unit':'ETH'}])
        for s in ['2 эфирный','https://x.test/2эфир','@2эфир','-2 эфир']:
            self.assertEqual(amounts_in(s,p),[])
        p['ETH']['enabled']=False
        self.assertEqual(amounts_in('2 эфир и 2 ETH',p),[])

if __name__=='__main__':unittest.main()
