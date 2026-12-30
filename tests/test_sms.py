import json
import urllib.error
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from accounts.sms import HttpSms

BODY = '{"messages": [{"to": "{number}", "text": "{text}"}], "from": "Kado"}'


@override_settings(SMS_URL='https://sms.exemple.test/envoi', SMS_AUTHORIZATION='Bearer cle', SMS_BODY=BODY, SMS_HEADERS='{"X-Compte": "7"}', SMS_FORMAT='json')
class HttpSmsTest(SimpleTestCase):
    def send(self, **result):
        with patch('accounts.sms._opener.open', **(result or {'return_value': MagicMock()})) as opened:
            HttpSms().send('+237691234567', 'Code « 12 » "essai"')
        return opened.call_args.args[0]

    def test_request_follows_the_settings(self):
        request = self.send()
        self.assertEqual(json.loads(request.data), {'messages': [{'to': '237691234567', 'text': 'Code « 12 » "essai"'}], 'from': 'Kado'})
        self.assertEqual((request.get_header('Authorization'), request.get_header('X-compte')), ('Bearer cle', '7'))

    @override_settings(SMS_FORMAT='form', SMS_BODY='{"to": "{phone}", "msg": "{text}"}')
    def test_form(self):
        self.assertEqual(parse_qs(self.send().data.decode()), {'to': ['+237691234567'], 'msg': ['Code « 12 » "essai"']})

    def test_failure_never_shows_the_number_or_the_key(self):
        for error in (urllib.error.HTTPError('https://x', 401, 'non', {}, None), TimeoutError()):
            with self.assertRaises(RuntimeError) as caught:
                self.send(side_effect=error)
            self.assertNotIn('691234567', str(caught.exception))
            self.assertNotIn('cle', str(caught.exception))

    @override_settings(SMS_URL='http://sms.exemple.test')
    def test_plain_http_is_refused(self):
        with self.assertRaises(ImproperlyConfigured):
            self.send()
