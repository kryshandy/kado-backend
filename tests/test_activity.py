"""Activité des clients : gardée avec accord, utile au commerçant, effacée à temps."""
from datetime import timedelta
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from activity.models import DailyTotal, Event
from activity.services import summarize
from ledger.models import Card

from .base import Shop, call


class ActivityTest(TestCase):
    def setUp(self):
        self.shop = Shop(per_day=9, threshold=50)
        self.people = [self._client(i) for i in range(5)]

    def _client(self, number):
        user = Shop.user()
        Card.objects.create(client=user, merchant=self.shop.merchant, client_number=number + 1)
        call('patch', '/me/reminders', user, {'activity': True})
        return user

    def _event(self, kind='REMINDER_SENT', ago=timedelta(hours=1), merchant=None, **more):
        return {'id': str(uuid4()), 'kind': kind, 'at': (timezone.now() - ago).isoformat(), 'merchantId': str(merchant or self.shop.merchant.id), **more}

    @staticmethod
    def _send(user, *events):
        return call('post', '/me/activity', user, {'source': 'APP', 'events': list(events)})

    def test_nothing_is_kept_without_agreement(self):
        other = Shop.user()
        self.assertEqual(self._send(other, self._event()).data, {'accepted': 0})
        self.assertFalse(Event.objects.exists())

    def test_sending_twice_counts_once(self):
        event = self._event()
        self._send(self.people[0], event)
        self._send(self.people[0], event)
        self.assertEqual(Event.objects.count(), 1)

    def test_strange_dates_and_shops(self):
        self._send(self.people[0], self._event(ago=timedelta(days=31)), self._event(ago=-timedelta(hours=1)))
        self.assertFalse(Event.objects.exists())
        self._send(self.people[0], self._event(merchant=Shop().merchant.id))
        self.assertIsNone(Event.objects.get().merchant, 'la boutique doit être dans les cartes du client')

    def test_position_is_never_accepted(self):
        self._send(self.people[0], self._event('NEARBY_SENT', latitude=3.87, longitude=11.54))
        self.assertFalse({f.name for f in Event._meta.fields} & {'latitude', 'longitude', 'position'})

    def test_merchant_sees_returns_but_no_small_group(self):
        for user in self.people[:4]:
            self._send(user, self._event())
        path = '/merchant/activity'
        self.assertIsNone(call('get', path, self.shop.manager).data['reminders'])
        self._send(self.people[4], self._event(), self._event('REMINDER_OPENED'))
        for user in self.people[:2]:
            call('post', '/scan', user, {'token': self.shop.ticket()})
        self.assertEqual(call('get', path, self.shop.manager).data['reminders'], {'people': 5, 'returned': 2, 'opened': 1})

    def test_withdrawing_erases_everything(self):
        self._send(self.people[0], self._event())
        call('patch', '/me/reminders', self.people[0], {'frequency': 'DAILY'})
        self.assertTrue(Event.objects.exists())
        call('patch', '/me/reminders', self.people[0], {'activity': False})
        self.assertFalse(Event.objects.exists())

    def test_closed_account(self):
        self._send(self.people[0], self._event())
        self.assertEqual(len(call('get', '/me/export', self.people[0]).data['activite']), 1)
        call('delete', '/me', self.people[0])
        self.assertFalse(Event.objects.exists())

    def test_old_details_go_totals_stay(self):
        for user in self.people:
            self._send(user, self._event())
        summarize()
        summarize()
        self.assertEqual(DailyTotal.objects.get().count, 5)
        Event.objects.update(occurred_at=timezone.now() - timedelta(days=181))
        self.assertEqual(summarize(), 5)
        self.assertFalse(Event.objects.exists())

    def test_totals_older_than_a_month_are_kept(self):
        DailyTotal.objects.create(day=timezone.localdate() - timedelta(days=200), kind='APP_OPENED', source='APP', count=12)
        summarize()
        self.assertEqual(DailyTotal.objects.get().count, 12)

    def test_team_view(self):
        self._send(self.people[0], self._event('APP_OPENED'))
        self.assertEqual(call('get', '/admin/activity', self.people[0]).status_code, 403)
        data = call('get', '/admin/activity', Shop.user(admin_role='READER')).data
        self.assertEqual((data['agreed'], data['activePeople'], data['totals']['APP_OPENED'], len(data['perDay'])), (5, 1, 1, 30))
