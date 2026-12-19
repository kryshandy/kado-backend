"""Rappels : quand, quoi, et jamais sans accord."""
import json
import os
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from cryptography.hazmat.primitives.asymmetric import ec
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from common.contracts import FOLDER, dump, read
from common.tokens import b64decode, b64encode
from ledger.models import Card, Counter
from merchants.models import Store
from reminders.models import PushSubscription, ReminderSettings, SentReminder
from reminders.push import encrypt, is_push_service, new_key
from reminders.rules import plan
from reminders.services import send_due
from sharing.models import ConsentEvent

from .base import FakeDevice, Shop, call

ENDPOINT = 'https://fcm.googleapis.com/fcm/send/abc'


class PlanTest(SimpleTestCase):
    """Les mêmes exemples sont rejoués par l'application mobile, qui programme ses rappels elle-même."""

    maxDiff = None

    def test_shared_examples(self):
        cases = read('rappels.json')
        for case in cases:
            found = [{**r, 'at': r['at'].isoformat()} for r in plan(case['cartes'], case['reglages'], case['debut'], case['fin'])]
            if os.environ.get('KADO_ECRIRE_CONTRATS'):
                case['attendu'] = found
            with self.subTest(case['nom']):
                self.assertEqual(found, case['attendu'])
        if os.environ.get('KADO_ECRIRE_CONTRATS'):
            (FOLDER / 'rappels.json').write_text(dump(cases), 'utf-8', newline='\n')


class PushTest(SimpleTestCase):
    def test_official_example(self):
        """RFC 8291, section 5 : mêmes clés, même message chiffré."""
        sender = ec.derive_private_key(int.from_bytes(b64decode('yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw')), ec.SECP256R1())
        found = encrypt(
            'When I grow up, I want to be a watermelon',
            'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4', 'BTBZMqHH6r4Tts7J_aSIgg',
            sender, b64decode('DGv6ra1nlYgDCS1FRnbzlw'))
        self.assertEqual(b64encode(found), 'DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN')

    def test_only_browser_services(self):
        for url in (ENDPOINT, 'https://wns2-par02p.notify.windows.com/w/?token=x', 'https://web.push.apple.com/Qx'):
            self.assertTrue(is_push_service(url), url)
        for url in ('http://fcm.googleapis.com/x', 'https://127.0.0.1/x', 'https://fcm.googleapis.com.pirate.cm/x', 'https://fcm.googleapis.com:8080/x',
                    'https://fcm.googleapis.com@pirate.cm/x', 'https://notify.windows.com.pirate.cm/x'):
            self.assertFalse(is_push_service(url), url)


@override_settings(PUSH_PRIVATE_KEY=new_key())
class RemindersTest(TestCase):
    def setUp(self):
        self.shop = Shop(threshold=5)
        self.client_user = Shop.user()
        self.card = Card.objects.create(client=self.client_user, merchant=self.shop.merchant, client_number=1)
        Counter.objects.create(card=self.card, program=self.shop.program, value=4)
        self.subscription = {'endpoint': ENDPOINT, 'p256dh': FakeDevice().public, 'auth': b64encode(bytes(16))}

    def _activate(self, **changes):
        data = {'enabled': True, 'frequency': 'DAILY', 'time': '10:00', 'allShops': True, **changes}
        response = call('patch', '/me/reminders', self.client_user, data)
        # Réglé la veille : les rappels d'aujourd'hui comptent.
        ReminderSettings.objects.update(updated_at=timezone.now() - timedelta(days=1))
        return response

    @staticmethod
    def _at(hour, minute=0):
        return timezone.localtime().replace(hour=hour, minute=minute, second=0, microsecond=0)

    def test_nothing_by_default(self):
        data = call('get', '/me/reminders', self.client_user).data
        self.assertEqual((data['enabled'], data['nearby'], data['next']), (False, False, None))
        self.assertFalse(ReminderSettings.objects.exists())

    def test_next_reminder_needs_the_shop_consent(self):
        data = call('patch', '/me/reminders', self.client_user, {'enabled': True}).data
        self.assertIsNone(data['next'])
        data = self._activate().data
        self.assertEqual(data['next']['body'], 'Encore 1 tampon chez Marché Test.')
        self.assertTrue(call('get', '/me/cards', self.client_user).data[0]['reminders'])

    def test_all_shops_keeps_a_clean_history(self):
        self._activate()
        self._activate()
        self.assertEqual(ConsentEvent.objects.count(), 1)

    def test_quiet_hours(self):
        for time in ('07:59', '20:01', '03:00'):
            self.assertEqual(call('patch', '/me/reminders', self.client_user, {'time': time}).status_code, 400, time)

    def test_unknown_endpoint_is_refused(self):
        bad = {**self.subscription, 'endpoint': 'https://192.168.1.1/admin'}
        self.assertEqual(call('post', '/me/reminders/browsers', self.client_user, bad).status_code, 400)
        self.assertEqual(call('post', '/me/reminders/browsers', self.client_user, {**self.subscription, 'auth': 'x'}).status_code, 400)

    def test_browser_follows_the_connected_person(self):
        other = Shop.user()
        for user in (self.client_user, other):
            self.assertEqual(call('post', '/me/reminders/browsers', user, self.subscription).status_code, 204)
        self.assertEqual(PushSubscription.objects.get().user, other)
        call('delete', '/me/reminders/browsers', self.client_user, {'endpoint': ENDPOINT})
        self.assertTrue(PushSubscription.objects.exists(), 'un compte ne désabonne pas celui d’un autre')

    def _subscribed(self):
        self._activate()
        call('post', '/me/reminders/browsers', self.client_user, self.subscription)

    def test_sent_once_at_the_right_time(self):
        self._subscribed()
        with mock.patch('reminders.services.send', return_value=True) as send:
            self.assertEqual(send_due(self._at(9, 59)), 0)
            self.assertEqual(send_due(self._at(10)), 1)
            self.assertEqual(send_due(self._at(10, 1)), 0)
            self.assertEqual(send.call_args[0][1]['title'], 'Votre cadeau approche')

    def test_too_late_is_not_sent(self):
        self._subscribed()
        with mock.patch('reminders.services.send', return_value=True):
            self.assertEqual(send_due(self._at(11)), 0)

    def test_failure_is_retried(self):
        self._subscribed()
        with mock.patch('reminders.services.send', return_value=False):
            self.assertEqual(send_due(self._at(10)), 0)
        self.assertFalse(SentReminder.objects.exists())
        with mock.patch('reminders.services.send', return_value=True):
            self.assertEqual(send_due(self._at(10, 1)), 1)

    def test_lost_phone_and_closed_account_stop_everything(self):
        self._subscribed()
        call('delete', '/me', self.client_user)
        self.assertFalse(PushSubscription.objects.exists() or ReminderSettings.objects.exists())


class StorePositionTest(TestCase):
    def setUp(self):
        self.shop = Shop()
        self.shop.staff.role = 'OWNER'
        self.shop.staff.save()
        self.path = f'/merchant/stores/{Store.objects.create(merchant=self.shop.merchant, name="Essos").id}'

    def _patch(self, **data):
        return call('patch', self.path, self.shop.manager, data)

    def test_position_is_set_then_removed(self):
        self.assertEqual(self._patch(latitude='3.871', longitude='11.541').data['latitude'], Decimal('3.871'))
        self.assertIsNone(self._patch(latitude=None, longitude=None).data['latitude'])

    def test_wrong_positions(self):
        for bad in ({'latitude': '3.871'}, {'latitude': '11.541', 'longitude': '3.871'}, {'latitude': '0', 'longitude': '0'}, {'latitude': '48.85', 'longitude': '2.35'}):
            self.assertEqual(self._patch(**bad).status_code, 400, bad)

    def test_only_the_owner_of_this_shop(self):
        self.assertEqual(call('patch', self.path, Shop().manager, {'name': 'X'}).status_code, 403)
        other = Shop()
        other.staff.role = 'OWNER'
        other.staff.save()
        self.assertEqual(call('patch', self.path, other.manager, {'name': 'X'}).status_code, 404)
