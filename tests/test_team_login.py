from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User

from .base import Shop, call, code


def bearer(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


class TeamLoginTest(TestCase):
    """Vrais jetons partout : ici, on vérifie justement ce qu'ils permettent."""

    def setUp(self):
        cache.clear()
        self.boss = Shop.user(admin_role='SUPER_ADMIN', email='chef@kado.test')

    def ask(self, email='chef@kado.test'):
        mail.outbox.clear()
        response = call('post', '/auth/team/code', data={'email': email})
        return response, mail.outbox[0].body[:6] if mail.outbox else None

    def enter(self, email='chef@kado.test'):
        return call('post', '/auth/team/login', data={'email': email, 'code': self.ask(email)[1]})

    def test_email_code_opens_the_back_office(self):
        answer = self.enter(' Chef@Kado.test ')
        self.assertEqual(answer.status_code, 200)
        team = bearer(answer.data['access'])
        self.assertEqual(team.get('/api/v1/me').data['adminRole'], 'SUPER_ADMIN')
        self.assertEqual(team.get('/api/v1/admin/team').status_code, 200)
        # Toujours vrai après un renouvellement.
        fresh = call('post', '/auth/refresh', data={'refresh': answer.data['refresh']}).data['access']
        self.assertEqual(bearer(fresh).get('/api/v1/admin/overview').status_code, 200)

    def test_phone_login_never_opens_the_back_office(self):
        with patch('accounts.sms.ConsoleSms.send') as sms:
            call('post', '/auth/code', data={'phone': self.boss.phone})
        answer = call('post', '/auth/login', data={'phone': self.boss.phone, 'code': sms.call_args[0][1][:6]})
        client = bearer(answer.data['access'])
        self.assertIsNone(client.get('/api/v1/me').data['adminRole'])
        for path in ('overview', 'team', 'activity', 'merchants', 'api-keys', 'audit'):
            self.assertEqual(client.get(f'/api/v1/admin/{path}').status_code, 403, path)
        # Enregistrer son profil depuis cette session ne touche pas au rôle.
        client.patch('/api/v1/me', {'firstName': 'Alice'}, format='json')
        self.assertEqual(User.objects.get(pk=self.boss.pk).admin_role, 'SUPER_ADMIN')

    def test_unknown_email_gets_the_same_answer_and_no_mail(self):
        Shop.user(email='ancien@kado.test')  # rôle retiré
        for email in ('inconnu@kado.test', 'ancien@kado.test'):
            response, sent = self.ask(email)
            self.assertEqual((response.status_code, sent), (204, None))

    def test_code_once_limited_and_bound_to_its_address(self):
        _, sent = self.ask()
        other = Shop.user(admin_role='READER', email='lecture@kado.test')
        self.assertEqual(code(call('post', '/auth/team/login', data={'email': other.email, 'code': sent})), 'CODE_INCORRECT')
        self.assertEqual(call('post', '/auth/team/login', data={'email': self.boss.email, 'code': sent}).status_code, 200)
        self.assertEqual(code(call('post', '/auth/team/login', data={'email': self.boss.email, 'code': sent})), 'CODE_INCORRECT')
        self.ask()
        self.ask()
        self.assertEqual(code(self.ask()[0]), 'TOO_MANY_REQUESTS')

    def test_removed_role_closes_the_open_session(self):
        helper = Shop.user(admin_role='SUPPORT', email='aide@kado.test')
        session = bearer(self.enter('aide@kado.test').data['access'])
        self.assertEqual(session.get('/api/v1/admin/overview').status_code, 200)
        change = {'phone': helper.phone, 'role': '', 'reason': 'Départ de l’équipe'}
        self.assertEqual(call('post', '/admin/team', self.boss, change).status_code, 204)
        self.assertEqual(session.get('/api/v1/admin/overview').status_code, 403)
        self.assertIsNone(User.objects.get(pk=helper.pk).email)

    def test_role_needs_a_free_email(self):
        new = Shop.user()
        change = {'phone': new.phone, 'role': 'FINANCE', 'reason': 'Arrivée dans l’équipe'}
        self.assertEqual(code(call('post', '/admin/team', self.boss, change)), 'INVALID_INPUT')
        self.assertEqual(code(call('post', '/admin/team', self.boss, {**change, 'email': 'CHEF@kado.test'})), 'ALREADY_EXISTS')
        self.assertEqual(call('post', '/admin/team', self.boss, {**change, 'email': 'Argent@kado.test'}).status_code, 204)
        self.assertEqual(self.enter('argent@kado.test').status_code, 200)

    @override_settings(EMAIL_BACKEND='accounts.mail.NotConfigured')
    def test_missing_mail_server_is_an_error_not_a_silence(self):
        with self.assertLogs('kado', 'ERROR'):
            self.assertEqual(call('post', '/auth/team/code', data={'email': 'inconnu@kado.test'}).status_code, 500)

    def test_first_administrator_command(self):
        with self.assertRaises(CommandError):  # il y en a déjà un
            call_command('premier_admin', '--numero', '691000077', '--email', 'premier@kado.test', verbosity=0)
        self.boss.delete()
        call_command('premier_admin', '--numero', '6 91 00 00 77', '--email', 'Premier@kado.test', verbosity=0)
        self.assertEqual(User.objects.get(phone='+237691000077').email, 'premier@kado.test')
        self.assertEqual(self.enter('premier@kado.test').status_code, 200)
