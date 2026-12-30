from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from ledger.models import Counter
from merchants.models import Store
from partner.models import ApiKey, Sale

from .base import FakeDevice, Shop, ago, call, code, register


class PartnerTest(TestCase):
    def setUp(self):
        self.shop = Shop(per_day=5, threshold=2)
        self.store = Store.objects.create(merchant=self.shop.merchant, name='Essos')
        self.admin = Shop.user(admin_role='COMPLIANCE')
        self.key = call('post', '/admin/api-keys', self.admin, {'storeId': str(self.store.id), 'label': 'Caisse ERP'}).data
        self.client_user = Shop.user()

    def api(self, method, path, data=None, secret=None):
        client = APIClient()
        return getattr(client, method)(f'/api/partner/v1{path}', data, format='json', headers={'Authorization': f'Bearer {secret or self.key["secret"]}'})

    def sell(self, reference, amount=5000, **extra):
        return self.api('post', '/sales', {'reference': reference, 'amount': amount, **extra})

    def count(self):
        return Counter.objects.get(card__client=self.client_user).value

    def scan(self, sale):
        return call('post', '/scan', self.client_user, {'token': sale.data['qr'].split('#')[1]})

    def test_key_is_stored_as_digest_and_can_be_revoked(self):
        self.assertFalse(ApiKey.objects.filter(digest=self.key['secret']).exists())
        self.assertNotIn('secret', call('get', '/admin/api-keys', self.admin).data[0])
        call('post', '/admin/api-keys', self.admin, {'storeId': str(self.store.id), 'label': 'Deuxième caisse'})
        self.assertEqual([k['label'] for k in call('get', '/admin/api-keys', self.admin).data], ['Deuxième caisse', 'Caisse ERP'])  # la liste suit la base
        self.assertEqual(self.api('get', '/status').data['store'], 'Essos')
        self.assertEqual(self.api('get', '/status', secret='kado_faux').status_code, 401)
        # Une clé de caisse n'ouvre rien d'autre que l'API partenaire.
        self.assertEqual(APIClient().get('/api/v1/me', headers={'Authorization': f'Bearer {self.key["secret"]}'}).status_code, 401)
        call('post', f'/admin/api-keys/{self.key["id"]}/revoke', self.admin, {'reason': 'Contrat terminé avec le client'})
        self.assertEqual(self.api('get', '/status').status_code, 401)

    def test_key_rights(self):
        body = {'storeId': str(self.store.id), 'label': 'Caisse'}
        self.assertEqual(call('post', '/admin/api-keys', Shop.user(admin_role='SUPPORT'), body).status_code, 403)
        owner = Shop()
        owner.staff.role = 'OWNER'
        owner.staff.save()
        self.assertEqual(code(call('post', '/merchant/api-keys', owner.manager, body)), 'PLAN_LIMIT')
        owner.merchant.plan = 'BUSINESS'
        owner.merchant.save()
        self.assertEqual(call('post', '/merchant/api-keys', owner.manager, body).status_code, 404)  # magasin d'un autre

    def test_sale_is_idempotent_and_scanned_once(self):
        first, again = self.sell('T-1', '5 000,00'), self.sell('t-1')
        self.assertEqual((first.status_code, first.data['status']), (201, 'WAITING_CLIENT'))
        self.assertEqual(Sale.objects.count(), 1)
        self.assertEqual(code(self.sell('T-1', 9000)), 'REFERENCE_CONFLICT')
        # Chiffrés à neuf, les deux QR diffèrent, mais mènent au même ticket : un seul gain.
        self.assertNotEqual(first.data['qr'], again.data['qr'])
        self.assertEqual(self.scan(first).status_code, 200)
        self.assertTrue(self.scan(again).data['replayed'])
        self.assertEqual(self.sell('T-1').data['status'], 'CREDITED')
        self.assertEqual(self.count(), 1)

    def test_client_code_credits_at_once(self):
        phone = register('/me/devices', self.client_user)
        sale = self.sell('T-1', clientCode=phone.sign(typ='C', t=ago()))
        self.assertEqual((sale.data['status'], sale.data['programs'][0]['after']), ('CREDITED', 1))
        self.assertTrue(sale.data['client'].startswith('Client n°'))
        # Code périmé : la vente est gardée, le client peut encore scanner son ticket.
        late = self.sell('T-2', clientCode=phone.sign(typ='C', t=ago(1)))
        self.assertEqual((late.data['status'], late.data['creditRefused']['code']), ('WAITING_CLIENT', 'CLIENT_CODE_STALE'))

    def test_client_code_serves_once(self):
        shown = register('/me/devices', self.client_user).sign(typ='C', t=ago())
        self.sell('T-1', clientCode=shown)
        self.assertEqual(self.sell('T-1', clientCode=shown).data['status'], 'CREDITED')  # la caisse renvoie la même vente
        self.assertEqual(self.sell('T-2', clientCode=shown).data['creditRefused']['code'], 'CLIENT_CODE_USED')

    def test_full_and_partial_refunds(self):
        self.scan(self.sell('T-1'))
        refund = {'refundReference': 'R-1', 'amount': 2000}
        self.assertEqual(self.api('post', '/sales/T-1/refund', refund).data['points'], 'RECALCULATED')
        self.assertEqual(self.api('post', '/sales/T-1/refund', refund).data['points'], 'ALREADY_DONE')
        self.assertEqual(self.count(), 1)
        self.assertEqual(code(self.api('post', '/sales/T-1/refund', {'refundReference': 'R-2', 'amount': 3001})), 'REFUND_TOO_HIGH')
        rest = self.api('post', '/sales/T-1/refund', {'refundReference': 'R-2'}).data
        self.assertEqual((rest['status'], rest['points'], self.count()), ('REFUNDED', 'REMOVED', 0))

    def test_refund_before_scan_makes_ticket_useless(self):
        sale = self.sell('T-1')
        self.api('post', '/sales/T-1/refund', {'refundReference': 'R-1'})
        self.assertEqual(code(self.scan(sale)), 'TICKET_EXPIRED')

    def test_reward_at_the_till_is_used_once(self):
        self.scan(self.sell('T-1'))
        reward = self.scan(self.sell('T-2')).data['unlocked'][0]
        token = call('post', f'/me/rewards/{reward["id"]}/show', self.client_user).data['token']
        self.assertEqual(self.api('post', '/rewards/redeem', {'rewardCode': token}).data['reward']['label'], 'un cadeau')
        # Le client part sans confirmer : la caisse clôt elle-même.
        self.assertEqual(self.api('post', f'/rewards/{reward["id"]}/deliver').data['status'], 'USED')
        self.assertEqual(self.api('post', f'/rewards/{reward["id"]}/deliver').status_code, 200)
        self.assertEqual(code(self.api('post', '/rewards/redeem', {'rewardCode': token})), 'REWARD_UNAVAILABLE')
        # L'achat qui a donné ce cadeau est rendu : on n'empêche pas le retour, les points restent.
        self.assertEqual(self.api('post', '/sales/T-2/refund', {'refundReference': 'R-1'}).data['points'], 'KEPT')

    def test_closed_software_receipt_number_then_evening_import(self):
        receipt = {'storeId': str(self.store.id), 'reference': 'a-77', 'amount': 5000}
        self.assertEqual(call('post', '/me/receipts', self.client_user, receipt).data['status'], 'WAITING_SHOP')
        call('post', '/me/receipts', Shop.user(), {**receipt, 'amount': 999})  # deviné : mauvais montant
        old = (timezone.now() - timedelta(days=4)).isoformat()
        rows = [{'reference': 'A-77', 'amount': 5000}, {'reference': 'A-78', 'amount': 700}, {'reference': 'A-1', 'amount': 700, 'occurredAt': old}]
        results = self.api('post', '/sales/import', {'sales': rows}).data['results']
        self.assertEqual([r['status'] for r in results], ['CREDITED', 'WAITING_CLIENT', 'REJECTED'])
        self.assertEqual(self.count(), 1)
        self.assertEqual(call('post', '/me/receipts', self.client_user, {**receipt, 'reference': 'A-78', 'amount': 700}).data['status'], 'CREDITED')
        day = self.api('get', '/sales').data
        self.assertEqual((day['count'], day['totalAmount']), (2, 5700))

    def test_mistyped_receipt_can_be_corrected(self):
        receipt = {'storeId': str(self.store.id), 'reference': 'X-1', 'amount': 12000}
        call('post', '/me/receipts', self.client_user, receipt)
        call('post', '/me/receipts', self.client_user, {**receipt, 'amount': 13000})
        self.assertEqual(self.api('post', '/sales/import', {'sales': [{'reference': 'X-1', 'amount': 13000}]}).data['results'][0]['status'], 'CREDITED')
        answers = [call('post', '/me/receipts', self.client_user, {**receipt, 'reference': 'X-2', 'amount': n}).status_code for n in range(100, 105)]
        self.assertEqual(answers, [200] * 4 + [429])  # corriger n'est pas deviner

    def test_one_bad_line_does_not_stop_the_file(self):
        self.shop.merchant.plan = 'BUSINESS'
        self.shop.merchant.save()
        rows = [{'reference': 'L-1', 'amount': 5000}, {'reference': 'L-2', 'amount': 5000, 'occurredAt': '2026-31-12T10:00:00'}, {'reference': 'L' * 80, 'amount': 5000}]
        results = call('post', '/merchant/sales/import', self.shop.manager, {'storeId': str(self.store.id), 'sales': rows}).data['results']
        self.assertEqual([r['status'] for r in results], ['WAITING_CLIENT', 'REJECTED', 'REJECTED'])
        self.assertIn('date', results[1]['message'])

    def test_receipt_guessing_is_limited(self):
        for i in range(10):
            call('post', '/me/receipts', self.client_user, {'storeId': str(self.store.id), 'reference': f'G-{i}', 'amount': 100})
        self.assertEqual(call('post', '/me/receipts', self.client_user, {'storeId': str(self.store.id), 'reference': 'G-99', 'amount': 100}).status_code, 429)

    def test_till_that_signs_its_own_tickets(self):
        till = FakeDevice()
        till.accept(self.api('post', '/terminals', {'publicKey': till.public, 'label': 'Caisse 3'}).data)
        token = till.sign(typ='O', n=1, a=5000, t=ago(5), r='T-9')
        self.assertEqual(self.api('post', '/sales/signed', {'sales': [{'sale': token}]}).data['results'][0]['status'], 'WAITING_CLIENT')
        self.assertEqual(call('post', '/scan', self.client_user, {'token': token}).status_code, 200)
