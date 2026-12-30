from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from time import sleep

from django.db import DatabaseError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from backoffice.models import Alert
from ledger.credit import credit_ticket
from ledger.models import Reward, Ticket, Transaction
from ledger.tickets import cancel_ticket
from merchants.models import Staff

from .base import Shop, ago, call, code, register


def together(tasks):
    """Lance les requêtes en même temps, chacune avec sa propre connexion à la base."""
    def run(task):
        try:
            return task()
        finally:
            connection.close()
    with ThreadPoolExecutor(len(tasks)) as pool:
        return list(pool.map(run, tasks))


class CashierWatchTest(TestCase):
    def test_old_purchases_sent_together_are_not_suspicious(self):
        shop, client = Shop(per_day=10, threshold=50), Shop.user()
        for day in range(8):
            ticket = Ticket.objects.create(merchant=shop.merchant, staff=shop.staff, amount=5000, occurred_at=timezone.now() - timedelta(days=2 * day),
                                           received_at=timezone.now(), expires_at=timezone.now() + timedelta(hours=1))
            credit_ticket(ticket.id, client)
        self.assertEqual(Alert.objects.count(), 0)

    def test_same_cashier_same_client_raises_one_alert(self):
        shop, client, other = Shop(per_day=10, threshold=50), Shop.user(), Shop.user()
        for _ in range(8):
            self.assertEqual(scan(client, shop.ticket()).status_code, 200)
        scan(other, shop.ticket())
        alert = Alert.objects.get()
        self.assertEqual((alert.kind, alert.details['matricule'], alert.details['achats']), ('SAME_CASHIER', '1042', 6))


def scan(client, token):
    return call('post', '/scan', client, {'token': token})


class ConcurrencyTest(TransactionTestCase):
    def test_twenty_clients_one_ticket(self):
        shop = Shop()
        token = shop.ticket()
        clients = [Shop.user() for _ in range(20)]
        answers = together([lambda c=c: scan(c, token) for c in clients])
        self.assertEqual(sorted(a.status_code for a in answers), [200] + [409] * 19)
        self.assertEqual(Transaction.objects.count(), 1)

    def test_same_client_sends_again(self):
        shop, client = Shop(), Shop.user()
        token = shop.ticket()
        answers = together([lambda: scan(client, token)] * 5)
        self.assertEqual({a.status_code for a in answers}, {200})
        self.assertEqual(len({a.data['transactionId'] for a in answers}), 1)

    def test_daily_limit_cannot_be_raced(self):
        shop, client = Shop(per_day=1), Shop.user()
        tokens = [shop.ticket() for _ in range(6)]
        answers = together([lambda t=t: scan(client, t) for t in tokens])
        self.assertEqual(sorted(a.status_code for a in answers), [200] + [429] * 5)
        # Un refus annule tout : le ticket n'est pas brûlé.
        self.assertEqual(Ticket.objects.filter(used_at=None).count(), 5)

    def test_scan_waiting_behind_a_cancellation_gives_nothing(self):
        shop, client = Shop(), Shop.user()
        token = shop.ticket()
        ticket_id, locked = Ticket.objects.get().id, Event()

        def cancel():
            with transaction.atomic():
                Ticket.objects.select_for_update().get(pk=ticket_id)
                locked.set()
                sleep(.4)  # le scan a commencé et attend ce verrou
                cancel_ticket(shop.merchant.id, ticket_id)

        def late_scan():
            locked.wait(5)
            return scan(client, token)
        _, answer = together([cancel, late_scan])
        self.assertEqual(code(answer), 'TICKET_EXPIRED')
        self.assertEqual(Transaction.objects.count(), 0)

    def test_offline_sale_sent_by_till_and_phone(self):
        shop, client = Shop(), Shop.user()
        till, phone = shop.terminal(), register('/me/devices', client)
        sale = till.sign(typ='O', n=1, a=5000, t=ago(5), s='1042', r='T-000871')
        sync = {'sales': [{'sale': sale, 'client': phone.sign(typ='C', t=ago(5))}]}
        answers = together([lambda: scan(client, sale), lambda: call('post', '/cashier/sync', shop.manager, sync)] * 3)
        self.assertEqual({a.status_code for a in answers}, {200})
        self.assertEqual(Transaction.objects.count(), 1)

    def test_reward_used_once(self):
        shop, client = Shop(threshold=1), Shop.user()
        reward = scan(client, shop.ticket()).data['unlocked'][0]['id']
        token = call('post', f'/me/rewards/{reward}/show', client).data['token']
        answers = together([lambda: call('post', '/cashier/rewards', shop.manager, {'token': token})] * 5)
        self.assertEqual(sorted(a.status_code for a in answers), [200, 409, 409, 409, 409])
        self.assertEqual(call('post', f'/me/rewards/{reward}/confirm', client).data['status'], 'USED')
        self.assertEqual(code(call('post', f'/me/rewards/{reward}/confirm', client)), 'REWARD_UNAVAILABLE')


class CreditTest(TestCase):
    def test_threshold_unlocks_and_resets(self):
        shop, client = Shop(per_day=5, threshold=2), Shop.user()
        scan(client, shop.ticket())
        result = scan(client, shop.ticket()).data
        self.assertEqual(result['unlocked'][0]['label'], 'un cadeau')
        self.assertEqual((result['programs'][0]['after'], result['programs'][0]['completed']), (0, 2))
        card = call('get', '/me/cards', client).data[0]
        self.assertEqual((card['programs'][0]['value'], len(card['rewards'])), (0, 1))

    def test_employee_earns_elsewhere_only(self):
        here, elsewhere = Shop(), Shop()
        self.assertEqual(code(scan(here.manager, here.ticket())), 'SELF_CREDIT_BLOCKED')
        self.assertEqual(scan(here.manager, elsewhere.ticket()).status_code, 200)

    def test_refusals(self):
        shop, client = Shop(), Shop.user()
        token = shop.ticket()
        Ticket.objects.update(expires_at=timezone.now())
        self.assertEqual(code(scan(client, token)), 'TICKET_EXPIRED')
        self.assertEqual(code(call('post', '/cashier/tickets', shop.manager, {'amount': 200_001})), 'AMOUNT_TOO_HIGH')
        self.assertEqual(code(call('post', '/cashier/tickets', shop.manager, {'amount': -5})), 'INVALID_INPUT')
        self.assertEqual(call('post', '/cashier/tickets', client, {'amount': 1000}).status_code, 403)
        # Nommer le commerce d'un autre ne donne aucun droit dessus.
        other = Shop()
        forged = call('post', '/cashier/tickets', other.manager, {'amount': 1000}, **{'X-Kado-Merchant': str(shop.merchant.id)})
        self.assertEqual(forged.status_code, 403)
        self.assertEqual(call('post', '/scan', None, {'token': token}).status_code, 401)
        Staff.objects.filter(pk=shop.staff.pk).update(is_active=False)
        self.assertEqual(call('post', '/cashier/tickets', shop.manager, {'amount': 1000}).status_code, 403)

    def test_points_cap_for_staff(self):
        shop = Shop(per_day=None, threshold=9999, counter={'type': 'POINTS', 'unit': 'achat', 'per': {'amount': 100, 'points': 1}})
        scan(Shop.user(), shop.ticket(200_000))
        self.assertEqual(code(call('post', '/cashier/tickets', shop.manager, {'amount': 1000})), 'STAFF_CAP_REACHED')

    def test_unconfirmed_reward_comes_back(self):
        shop, client = Shop(threshold=1), Shop.user()
        reward = scan(client, shop.ticket()).data['unlocked'][0]['id']
        token = call('post', f'/me/rewards/{reward}/show', client).data['token']
        call('post', '/cashier/rewards', shop.manager, {'token': token})
        Reward.objects.update(reserved_until=timezone.now() - timedelta(seconds=1))
        self.assertEqual(call('get', '/me/cards', client).data[0]['rewards'][0]['status'], 'AVAILABLE')
        self.assertEqual(call('post', '/cashier/rewards', shop.manager, {'token': token}).status_code, 200)
        self.assertEqual(code(call('post', '/cashier/rewards', Shop().manager, {'token': token})), 'REWARD_ELSEWHERE')

    def test_ledger_cannot_be_rewritten(self):
        scan(Shop.user(), Shop().ticket())
        for change in (lambda: Transaction.objects.update(amount=1), lambda: Transaction.objects.all()._raw_delete('default')):
            with self.assertRaises(DatabaseError), transaction.atomic():
                change()
