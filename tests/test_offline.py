from uuid import uuid4

from django.test import TestCase

from backoffice.models import Alert
from ledger.models import Ticket, Transaction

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

    def test_owner_offline_sale_is_kept_but_watched(self):
        shop = Shop()
        till, big = shop.terminal(), {'a': 900_000, 't': ago(), 's': '1042'}
        self.assertEqual(self.sync(shop, {'sale': till.sign('O', n=1, **big)})[0]['code'], 'AMOUNT_TOO_HIGH')
        shop.staff.role = 'OWNER'
        shop.staff.save()
        self.assertNotIn('code', self.sync(shop, {'sale': till.sign('O', n=2, **big)})[0])
        self.assertEqual(Alert.objects.get().kind, 'OWNER_OFFLINE')

    def test_revoked_or_foreign_till(self):
        mine, other = Shop(), Shop()
        till = mine.terminal()
        item = {'sale': till.sign(typ='O', n=1, a=5000, t=ago())}
        self.assertEqual(self.sync(other, item)[0]['code'], 'FORBIDDEN')
        path, reason = f'/merchant/terminals/{till.id}/revoke', {'reason': 'caisse volée ce matin'}
        self.assertEqual(call('post', path, other.manager, reason).status_code, 404)
        self.assertEqual(call('post', path, mine.manager, reason).status_code, 204)
        self.assertEqual(self.sync(mine, item)[0]['code'], 'DEVICE_REVOKED')

    def test_cashier_scans_client_online_without_till(self):
        shop, client, other = Shop(per_day=9), Shop.user(), Shop.user()
        phone, sale = register('/me/devices', client), str(uuid4())

        def credit(who=shop.manager, **changes):
            return call('post', '/cashier/credits', who, {'id': sale, 'amount': 5000, 'client': phone.sign(typ='C', t=ago()), **changes})
        first, again = credit(), credit()  # la réponse s'est perdue, la caisse recommence
        self.assertEqual((first.data['status'], first.data['replayed'], again.data['replayed']), ('CREDITED', False, True))
        self.assertEqual(Transaction.objects.count(), 1)
        self.assertEqual(code(credit(amount=9000)), 'FORBIDDEN')
        self.assertEqual(code(credit(Shop().manager)), 'FORBIDDEN')
        self.assertEqual(code(credit(client)), 'FORBIDDEN')
        self.assertEqual(code(credit(client=register('/me/devices', other).sign(typ='C', t=ago()))), 'TICKET_USED')
        self.assertEqual(code(credit(id=str(uuid4()), client=phone.sign(typ='C', t=ago(1)))), 'CLIENT_CODE_STALE')
        own = register('/me/devices', shop.manager).sign(typ='C', t=ago())
        self.assertEqual(code(credit(id=str(uuid4()), client=own)), 'SELF_CREDIT_BLOCKED')
        self.assertEqual((Transaction.objects.count(), Ticket.objects.count()), (1, 1))  # un refus ne laisse rien

    def test_refuses_invalid_key(self):
        for key in ('abc', 'A' * 87, 'é'):
            self.assertEqual(call('post', '/me/devices', Shop.user(), {'publicKey': key, 'label': 'x téléphone'}).status_code, 400)

    def test_client_code_serves_once(self):
        shop, client = Shop(per_day=9), Shop.user()
        till, phone = shop.terminal(), register('/me/devices', client)
        shown = phone.sign(typ='C', t=ago())

        def scan(client_code, sale=None):
            return call('post', '/cashier/credits', shop.manager, {'id': str(sale or uuid4()), 'amount': 5000, 'client': client_code})
        self.assertEqual(scan(shown).status_code, 200)
        self.assertEqual(code(scan(shown)), 'CLIENT_CODE_USED')
        self.assertEqual(self.sync(shop, {'sale': till.sign('O', n=1, a=5000, t=ago()), 'client': shown})[0]['code'], 'CLIENT_CODE_USED')
        self.assertEqual(Transaction.objects.count(), 1)  # le crédit refusé n'a rien laissé
        self.assertEqual(scan(phone.sign(typ='C', t=ago())).status_code, 200)

    def test_refused_credit_does_not_burn_the_code(self):
        shop, other, client = Shop(per_day=1), Shop(), Shop.user()
        phone = register('/me/devices', client)
        call('post', '/cashier/credits', shop.manager, {'id': str(uuid4()), 'amount': 5000, 'client': phone.sign(typ='C', t=ago())})
        shown = phone.sign(typ='C', t=ago())
        refused = call('post', '/cashier/credits', shop.manager, {'id': str(uuid4()), 'amount': 5000, 'client': shown})
        self.assertEqual(code(refused), 'LIMIT_REACHED')
        self.assertEqual(call('post', '/cashier/credits', other.manager, {'id': str(uuid4()), 'amount': 5000, 'client': shown}).status_code, 200)

    def test_oversized_sale_number_does_not_block_the_queue(self):
        shop = Shop()
        till = shop.terminal()
        results = self.sync(shop, {'sale': till.sign('O', n=10**25, a=5000, t=ago())}, {'sale': till.sign('O', n=1, a=5000, t=ago())})
        self.assertEqual([r.get('code', r['status']) for r in results], ['INVALID_TOKEN', 'WAITING_CLIENT'])

    def test_dismissed_cashier_keeps_only_earlier_sales(self):
        shop, person = Shop(), Shop.user()
        till = shop.terminal()
        added = call('post', '/merchant/team', shop.manager, {'phone': person.phone, 'firstName': 'Marie', 'role': 'CASHIER'}).data
        call('patch', f"/merchant/team/{added['id']}", shop.manager, {'isActive': False})

        def sale(n, hours):
            return self.sync(shop, {'sale': till.sign('O', n=n, a=5000, t=ago(hours), s=added['code'])})[0]
        self.assertEqual(sale(1, 1)['status'], 'WAITING_CLIENT')
        self.assertEqual(sale(2, -.02).get('code'), 'FORBIDDEN')
