from django.test import TestCase

from backoffice.models import Alert
from ledger.models import Transaction

from .base import FakeDevice, Shop, ago, call, code, register


class OfflineTest(TestCase):
    def sync(self, shop, *sales):
        return call('post', '/cashier/sync', shop.manager, {'sales': list(sales)}).data['results']

    def test_till_and_client_both_offline(self):
        shop, client = Shop(), Shop.user(first_name='Paul')
        till, phone = shop.terminal(), register('/me/devices', client)
        item = {'sale': till.sign(typ='O', n=1, a=5000, t=ago(5), s='1042'), 'client': phone.sign(typ='C', t=ago(5))}
        first, again = self.sync(shop, item)[0], self.sync(shop, item)[0]
        self.assertEqual((first['status'], first['replayed'], again['replayed']), ('CREDITED', False, True))
        self.assertRegex(first['client'], r'^Client n° \d+$')  # Paul n'a rien partagé
        self.assertEqual(Transaction.objects.count(), 1)

    def test_each_refusal_has_its_reason_and_blocks_nothing(self):
        shop, client = Shop(), Shop.user()
        till, phone, stranger = shop.terminal(), register('/me/devices', client), FakeDevice()
        stranger.id, stranger.secret = till.id, till.secret  # se fait passer pour la caisse, sans sa clé de signature
        results = self.sync(
            shop,
            {'sale': till.sign(typ='O', n=1, a=5000, t=ago(1))},
            {'sale': till.sign(typ='O', n=1, a=90000, t=ago(1))},
            {'sale': till.sign(typ='O', n=2, a=5000, t=ago(80))},
            {'sale': till.sign(typ='O', n=3, a=5000, t=ago(-2))},
            {'sale': till.sign(typ='O', n=4, a=5000, t=ago(2)), 'client': phone.sign(typ='C', t=ago(0))},
            {'sale': stranger.sign(typ='O', n=5, a=5000, t=ago(1))},
            {'sale': till.sign(typ='O', n=6, a=900_000, t=ago(1), s='1042')},
            {'sale': phone.sign(typ='C', t=ago(0))},
            {'sale': till.sign(typ='O', n=7, a=5000, t=ago(0)), 'client': phone.sign(typ='C', t=ago(0))},
        )
        self.assertEqual([r.get('code', r['status']) for r in results], [
            'WAITING_CLIENT', 'DEVICE_CONFLICT', 'OFFLINE_TOO_OLD', 'DEVICE_CLOCK', 'CLIENT_CODE_STALE',
            'INVALID_TOKEN', 'AMOUNT_TOO_HIGH', 'INVALID_TOKEN', 'CREDITED',
        ])
        self.assertEqual(Alert.objects.filter(kind='DEVICE_CONFLICT').count(), 1)

    def test_rule_and_limit_of_the_purchase_day(self):
        shop, client = Shop(per_day=1), Shop.user()
        till = shop.terminal()
        shop.publish(2, days_ago=1, name='Nouvelle règle')

        def scan(n, hours):
            return call('post', '/scan', client, {'token': till.sign(typ='O', n=n, a=5000, t=ago(hours))})
        self.assertEqual(scan(1, 48).data['programs'][0]['name'], 'Fidélité')
        self.assertEqual(code(scan(2, 48)), 'LIMIT_REACHED')
        self.assertEqual(scan(3, 0).data['programs'][0]['name'], 'Nouvelle règle')

    def test_revoked_or_foreign_till(self):
        mine, other = Shop(), Shop()
        till = mine.terminal()
        item = {'sale': till.sign(typ='O', n=1, a=5000, t=ago())}
        self.assertEqual(self.sync(other, item)[0]['code'], 'FORBIDDEN')
        path, reason = f'/merchant/terminals/{till.id}/revoke', {'reason': 'caisse volée ce matin'}
        self.assertEqual(call('post', path, other.manager, reason).status_code, 404)
        self.assertEqual(call('post', path, mine.manager, reason).status_code, 204)
        self.assertEqual(self.sync(mine, item)[0]['code'], 'DEVICE_REVOKED')

    def test_refuses_invalid_key(self):
        for key in ('abc', 'A' * 87, 'é'):
            self.assertEqual(call('post', '/me/devices', Shop.user(), {'publicKey': key, 'label': 'x téléphone'}).status_code, 400)
