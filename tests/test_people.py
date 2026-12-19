from datetime import date
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase

from backoffice.models import AuditLog
from sharing.models import ConsentEvent

from .base import Shop, call, code


class SharingTest(TestCase):
    def test_shop_sees_only_what_is_granted(self):
        shop, client = Shop(), Shop.user(first_name='Paul', last_name='Essomba', birth_date=date(1998, 3, 14), sex='M')
        path = f'/me/shops/{shop.merchant.id}/sharing'
        self.assertEqual(call('get', path, client).status_code, 404)  # pas encore de carte
        call('post', '/scan', client, {'token': shop.ticket()})

        def seen():
            return call('get', '/merchant/clients', shop.manager).data['results'][0]
        self.assertRegex(seen()['label'], '^Client n°')
        self.assertEqual([seen()[k] for k in ('phone', 'birthday', 'sex')], [None, None, None])
        call('patch', path, client, {'FIRST_NAME': True, 'BIRTHDAY': True})
        self.assertEqual([seen()[k] for k in ('label', 'phone', 'birthday', 'sex')], ['Paul', None, '14/03', None])
        self.assertRegex(call('patch', path, client, {'FIRST_NAME': False}).data['seenByShop']['label'], '^Client n°')
        self.assertRegex(seen()['label'], '^Client n°')
        self.assertEqual(call('patch', path, client, {'SALAIRE': True}).status_code, 400)
        self.assertEqual(ConsentEvent.objects.filter(client_id=client.id).count(), 3)


class BackofficeTest(TestCase):
    def test_roles_reason_and_audit(self):
        shop = Shop()
        compliance, finance = Shop.user(admin_role='COMPLIANCE'), Shop.user(admin_role='FINANCE')
        path = f'/admin/merchants/{shop.merchant.id}/status'
        suspend = {'status': 'SUSPENDED', 'reason': 'Documents expirés, relance sans réponse'}
        for who in (shop.manager, finance):
            self.assertEqual(call('post', path, who, suspend).status_code, 403)
        self.assertEqual(call('post', path, compliance, {**suspend, 'reason': 'ok'}).status_code, 400)
        self.assertEqual(call('post', path, compliance, suspend).status_code, 200)
        self.assertEqual(code(call('post', '/cashier/tickets', shop.manager, {'amount': 1000})), 'MERCHANT_UNAVAILABLE')
        self.assertEqual(AuditLog.objects.filter(action='MERCHANT_STATUS').count(), 1)
        self.assertEqual(call('get', '/admin/audit', finance).status_code, 403)
        self.assertEqual(call('get', '/admin/overview', finance).data['activeMerchants'], 0)


class LoginTest(TestCase):
    def setUp(self):
        cache.clear()  # remet les limites d'essais à zéro

    def send(self, phone='6 91 23 45 67'):
        with patch('accounts.sms.ConsoleSms.send') as sms:
            response = call('post', '/auth/code', data={'phone': phone})
        return response, sms.call_args and sms.call_args[0][1][:6]

    def test_login_then_code_is_dead(self):
        _, sms_code = self.send()
        data = {'phone': '+237691234567', 'code': sms_code}
        tokens = call('post', '/auth/login', data=data).data
        self.assertTrue(tokens['isNew'])
        me = self.client.get('/api/v1/me', headers={'Authorization': f'Bearer {tokens["access"]}'})
        self.assertEqual(me.json()['phone'], '+237691234567')
        self.assertEqual(code(call('post', '/auth/login', data=data)), 'CODE_INCORRECT')
        call('post', '/auth/logout', data={'refresh': tokens['refresh']})
        self.assertEqual(call('post', '/auth/refresh', data={'refresh': tokens['refresh']}).status_code, 401)

    def test_five_attempts_and_three_sms(self):
        _, sms_code = self.send()
        wrong = '000000' if sms_code != '000000' else '111111'
        for _ in range(5):
            call('post', '/auth/login', data={'phone': '691234567', 'code': wrong})
        self.assertEqual(code(call('post', '/auth/login', data={'phone': '691234567', 'code': sms_code})), 'CODE_INCORRECT')
        self.send(), self.send()
        self.assertEqual(code(self.send()[0]), 'TOO_MANY_REQUESTS')
        self.assertEqual(self.send('12345')[0].status_code, 400)
