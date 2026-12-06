import unittest
from unittest.mock import patch
from live_football import FootballError
from forecast_source_retry import fetch


class RetryTests(unittest.TestCase):
    def test_recovers_503(self):
        with patch('soccer365_cooldown.check'), patch('forecast_source_retry.time.sleep') as sleep, patch('soccer365_football.fetch', side_effect=[FootballError('soccer365_http_503'), 'page']) as source:
            self.assertEqual(fetch('url'), 'page')
            self.assertEqual(source.call_count, 2)
            sleep.assert_called_once_with(5)

    def test_exhausted_does_not_fake_success(self):
        with patch('soccer365_cooldown.check'), patch('forecast_source_retry.time.sleep') as sleep, patch('soccer365_football.fetch', side_effect=FootballError('soccer365_http_503')) as source:
            with self.assertRaises(FootballError): fetch('url')
            self.assertEqual(source.call_count, 3)
            self.assertEqual(sleep.call_count, 2)

    def test_blocked_or_bad_data_not_retried(self):
        for reason in ('soccer365_http_403', 'soccer365_http_429', 'soccer365_captcha_required', 'soccer365_retry_after', 'soccer365_wrong_teams'):
            with self.subTest(reason=reason), patch('soccer365_cooldown.check'), patch('forecast_source_retry.time.sleep') as sleep, patch('soccer365_football.fetch', side_effect=FootballError(reason)) as source:
                with self.assertRaises(FootballError): fetch('url')
                source.assert_called_once()
                sleep.assert_not_called()

    def test_shared_pause_prevents_request(self):
        with patch('soccer365_cooldown.check', side_effect=FootballError('soccer365_retry_after_cooldown')), patch('soccer365_football.fetch') as source:
            with self.assertRaises(FootballError): fetch('url')
            source.assert_not_called()
