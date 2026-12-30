from io import StringIO

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings

from accounts.essai import PHONES, TEAM_DOMAIN, trial_code
from accounts.models import User
from backoffice.management.commands.comptes_essai import PEOPLE, TEAM
from ledger.models import Reward, Transaction
from merchants.models import Merchant, Staff

from .base import call
from .test_team_login import bearer


def prepare():
    call_command('comptes_essai', stdout=StringIO())


@override_settings(COMPTES_ESSAI=True, SMS_BACKEND='accounts.sms.NotConfigured')
class TrialAccountsTest(TestCase):
    def setUp(self):
        cache.clear()

    def _login(self, target):
        team = '@' in target
        path, field = ('/auth/team', 'email') if team else ('/auth', 'phone')
        self.assertEqual(call('post', f'{path}/code', data={field: target}).status_code, 204)
        cache.clear()
        return call('post', f'{path}/login', data={field: target, 'code': trial_code(target)})

    def test_every_account_opens_with_its_role(self):
        prepare()
        for end, (*_, jobs) in PEOPLE.items():
            me = bearer(self._login(PHONES + end).data['access']).get('/api/v1/me').data
            self.assertEqual(sorted(j['role'] for j in me['jobs']), sorted(role for _, role, _ in jobs), end)
            self.assertIsNone(me['adminRole'])
        for name, role in TEAM.values():
            self.assertEqual(bearer(self._login(name + TEAM_DOMAIN).data['access']).get('/api/v1/me').data['adminRole'], role)
        self.assertEqual(mail.outbox, [])
        self.assertTrue(Reward.objects.filter(card__client__phone=PHONES + '001', status='AVAILABLE').exists())
        self.assertTrue(self._login(PHONES + '222').data['isNew'])  # un numéro libre sert à essayer l'inscription

    def test_restart_changes_nothing_and_a_deleted_account_comes_back(self):
        prepare()
        before = Transaction.objects.count(), User.objects.count(), Merchant.objects.count()
        Merchant.objects.filter(status='PENDING').update(status='ACTIVE')  # un essai en cours
        prepare()
        self.assertEqual((Transaction.objects.count(), User.objects.count(), Merchant.objects.count()), before)
        self.assertFalse(Merchant.objects.filter(status='PENDING').exists())
        marie = bearer(self._login(PHONES + '002').data['access'])
        self.assertEqual(marie.delete('/api/v1/me').status_code, 204)
        prepare()
        self.assertEqual(Staff.objects.get(user__phone=PHONES + '002').role, 'CASHIER')

    def test_switching_off_closes_everything_and_on_reopens(self):
        prepare()
        old = trial_code(PHONES + '001')
        with override_settings(COMPTES_ESSAI=False):
            prepare()
            self.assertIsNone(trial_code(PHONES + '001'))
            self.assertFalse(User.objects.filter(is_active=True).exists())
            self.assertFalse(Merchant.objects.filter(status='ACTIVE').exists())
            self.assertEqual(call('post', '/auth/login', data={'phone': PHONES + '001', 'code': old}).status_code, 400)
        prepare()
        self.assertEqual(self._login(PHONES + '001').status_code, 200)
        self.assertEqual(Merchant.objects.filter(status='ACTIVE').count(), 2)

    def test_codes_are_not_shared_and_other_people_keep_random_ones(self):
        self.assertNotEqual(trial_code(PHONES + '001'), trial_code('chef' + TEAM_DOMAIN))
        self.assertIsNone(trial_code('+237691000001'))
        self.assertIsNone(trial_code('chef@kado.test'))

    def test_does_not_prevent_the_real_first_admin(self):
        prepare()
        call_command('premier_admin', numero='691000077', email='vrai@kado.test', stdout=StringIO())
        self.assertTrue(User.objects.filter(email='vrai@kado.test', admin_role='SUPER_ADMIN').exists())

    def test_startup_survives_a_failure(self):
        with self.assertLogs('kado', 'ERROR'), override_settings(BASE_DIR=None):
            call_command('demarrage', stdout=StringIO(), stderr=StringIO())


class NoTrialByDefaultTest(TestCase):
    def test_nothing_is_created(self):
        prepare()
        self.assertEqual((User.objects.count(), Merchant.objects.count()), (0, 0))
