"""Défauts trouvés en utilisant Kado comme de vrais utilisateurs, le 30 décembre 2026."""
from io import StringIO
from unittest.mock import patch

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from ledger.models import Counter, Reward
from ledger.reversal import reverse
from loyalty.definition import DefinitionSerializer
from merchants.models import Staff

from .base import Shop, call


def scan(shop, client, amount=5000):
    return call('post', '/scan', client, {'token': shop.ticket(amount)})


class ChangedRuleTest(TestCase):
    def _progress(self, stamps, tiers, cycle='RESET'):
        shop, client = Shop(per_day=50), Shop.user()
        for _ in range(stamps):
            scan(shop, client)
        gift = shop.definition['tiers'][0]['reward']
        shop.publish(2, 0, cycle=cycle, tiers=[{'threshold': t, 'reward': {**gift, 'label': f'cadeau {t}'}} for t in tiers])
        answer = scan(shop, client).data
        return [r['label'] for r in answer['unlocked']], Counter.objects.get(card__client=client).value

    def test_lower_threshold_gives_the_gift(self):
        self.assertEqual(self._progress(4, [3]), (['cadeau 3'], 0))
        self.assertEqual(self._progress(4, [3], 'CARRY_OVER'), (['cadeau 3'], 2))

    def test_every_new_tier_already_passed_is_given(self):
        self.assertEqual(self._progress(4, [3, 10]), (['cadeau 3'], 5))

    def test_gift_is_given_once(self):
        shop, client = Shop(per_day=50, threshold=2), Shop.user()
        gift = shop.definition['tiers'][0]['reward']
        two = [{'threshold': t, 'reward': gift} for t in (2, 9)]
        shop.publish(2, 1, tiers=two)
        scan(shop, client), scan(shop, client)
        shop.publish(3, 0, tiers=two)
        scan(shop, client), scan(shop, client)
        self.assertEqual(Reward.objects.filter(card__client=client).count(), 1)

    def _tiers(self, *thresholds):
        gift = Shop().definition['tiers'][0]['reward']
        return [{'threshold': t, 'reward': gift} for t in thresholds]

    def test_raised_tier_is_not_given_twice(self):
        shop, client = Shop(per_day=50, threshold=2), Shop.user()
        shop.publish(2, 2, tiers=self._tiers(2, 9))
        for _ in range(4):
            scan(shop, client)
        shop.publish(3, 0, tiers=self._tiers(3, 9))
        scan(shop, client)
        self.assertEqual(Reward.objects.filter(card__client=client).count(), 1)

    def test_reversal_gives_the_gift_back_next_time(self):
        shop, client = Shop(per_day=50, threshold=10), Shop.user()
        for _ in range(4):
            scan(shop, client)
        shop.publish(2, 0, tiers=self._tiers(3))
        won = scan(shop, client).data
        self.assertEqual(len(won['unlocked']), 1)
        reverse(won['transactionId'], shop.manager, 'essai')
        self.assertEqual(len(scan(shop, client).data['unlocked']), 1)

    def test_same_rule_sent_twice_is_created_once(self):
        shop = Shop()
        Staff.objects.filter(pk=shop.staff.pk).update(role='OWNER')
        shop.merchant.plan = 'BUSINESS'
        shop.merchant.save()
        rule = {**shop.definition, 'tiers': self._tiers(7)}
        first, again = [call('post', '/merchant/programs', shop.manager, rule) for _ in range(2)]
        self.assertEqual((first.status_code, again.status_code, again.data['id']), (201, 201, first.data['id']))

    def test_counter_type_is_fixed(self):
        shop = Shop()
        Staff.objects.filter(pk=shop.staff.pk).update(role='OWNER')
        points = {**shop.definition, 'counter': {'type': 'POINTS', 'unit': 'achat', 'per': {'amount': 100, 'points': 1}}}
        answer = call('put', f'/merchant/programs/{shop.program.id}', shop.manager, points)
        self.assertEqual(answer.data['error']['code'], 'COUNTER_CHANGED')
        self.assertEqual(call('put', f'/merchant/programs/{shop.program.id}', shop.manager, shop.definition).status_code, 200)

    def test_partial_limits_are_completed(self):
        for limits in ({}, {'maxPointsPerTransaction': 5}, {'maxCreditsPerClientPerDay': 2}):
            data = DefinitionSerializer(data={**Shop().definition, 'limits': limits})
            data.is_valid(raise_exception=True)
            self.assertEqual(set(data.validated_data['limits']), {'maxCreditsPerClientPerDay', 'maxPointsPerTransaction'})

    def test_card_shows_the_rule_closest_to_its_gift(self):
        from loyalty.models import Program, ProgramVersion
        shop, client = Shop(threshold=5), Shop.user()
        scan(shop, client)
        for _ in range(3):  # identifiants au hasard : l'ordre ne doit pas en dépendre
            other = Program.objects.create(merchant=shop.merchant, status='ACTIVE')
            ProgramVersion.objects.create(program=other, number=1, definition=shop.definition, display_text='y', published_by=shop.manager, published_at=timezone.now())
        self.assertEqual([p['value'] for p in call('get', '/me/cards', client).data[0]['programs']], [1, 0, 0, 0])


class TillTest(TestCase):
    def test_owner_alone_is_never_locked_out(self):
        shop = Shop(per_day=50, counter={'type': 'POINTS', 'unit': 'achat', 'per': {'amount': 1000, 'points': 1000}})
        scan(shop, Shop.user(), 3000)
        self.assertEqual(call('post', '/cashier/tickets', shop.manager, {'amount': 1000}).status_code, 429)
        Staff.objects.filter(pk=shop.staff.pk).update(role='OWNER')
        for amount in (1000, 900_000):
            self.assertEqual(call('post', '/cashier/tickets', shop.manager, {'amount': amount}).status_code, 201)
        self.assertEqual(call('get', '/me', shop.manager).data['jobs'][0]['maxAmount'], 10_000_000)

    def test_blocked_client_earns_nothing(self):
        shop, client = Shop(), Shop.user()
        client.is_active = False
        client.save()
        self.assertEqual(scan(shop, client).status_code, 403)


class FirstAdminTest(TestCase):
    def _start(self, **env):
        with patch.dict('os.environ', env):
            call_command('premier_admin', '--au-demarrage', stdout=StringIO(), stderr=StringIO())
        return list(User.objects.filter(admin_role='SUPER_ADMIN').values_list('email', flat=True))

    def test_created_at_startup_only_when_asked(self):
        self.assertEqual(self._start(), [])
        mine = {'PREMIER_ADMIN_NUMERO': '690000777', 'PREMIER_ADMIN_EMAIL': 'chef@kado.test'}
        self.assertEqual(self._start(**mine), ['chef@kado.test'])
        self.assertEqual(self._start(**mine), ['chef@kado.test'])  # chaque redémarrage repasse ici

    def test_never_stops_the_server_and_never_replaces_someone(self):
        self.assertEqual(self._start(PREMIER_ADMIN_NUMERO='12', PREMIER_ADMIN_EMAIL='x'), [])
        self._start(PREMIER_ADMIN_NUMERO='690000777', PREMIER_ADMIN_EMAIL='chef@kado.test')
        self.assertEqual(self._start(PREMIER_ADMIN_NUMERO='690000778', PREMIER_ADMIN_EMAIL='autre@kado.test'), ['chef@kado.test'])


class RewardDeskTest(TestCase):
    def setUp(self):
        self.shop, self.client_ = Shop(threshold=1), Shop.user()
        self.purchase = scan(self.shop, self.client_).data
        self.id = self.purchase['unlocked'][0]['id']

    def _reserve(self, shop=None):
        token = call('post', f'/me/rewards/{self.id}/show', self.client_).data['token']
        return call('post', '/cashier/rewards', (shop or self.shop).manager, {'token': token})

    def test_not_now_gives_the_gift_back(self):
        self.assertEqual(self._reserve().status_code, 200)
        self.assertEqual(self._reserve().data['error']['code'], 'REWARD_RESERVED')
        self.assertEqual(call('delete', f'/cashier/rewards/{self.id}', self.shop.manager).status_code, 204)
        self.assertEqual(self._reserve().status_code, 200)

    def test_two_tills_cannot_both_take_it(self):
        self._reserve()
        self.shop.manager = Shop.user()
        Staff.objects.create(user=self.shop.manager, merchant=self.shop.merchant, role='CASHIER', code='2000')
        self.assertEqual(self._reserve().data['error']['code'], 'REWARD_RESERVED')
        call('delete', f'/cashier/rewards/{self.id}', self.shop.manager)  # la réservation d'un autre ne se libère pas
        self.assertEqual(Reward.objects.get(pk=self.id).status, 'RESERVED')

    def test_other_shop_is_told_so(self):
        self.assertEqual(self._reserve(Shop()).data['error']['code'], 'REWARD_ELSEWHERE')

    def test_lapsed_reservation_does_not_block_a_reversal(self):
        self._reserve()
        url, reason = f'/merchant/transactions/{self.purchase["transactionId"]}/reverse', {'reason': 'Montant tapé de travers'}
        self.assertEqual(call('post', url, self.shop.manager, reason).status_code, 409)
        Reward.objects.filter(pk=self.id).update(reserved_until=timezone.now())
        self.assertLess(call('post', url, self.shop.manager, reason).status_code, 300)


class AccountTest(TestCase):
    def test_employee_may_delete_the_account_but_not_the_owner(self):
        shop = Shop()
        cashier = Shop.user()
        job = Staff.objects.create(user=cashier, merchant=shop.merchant, role='CASHIER', code='2000')
        self.assertEqual(call('delete', '/me', cashier).status_code, 204)
        job.refresh_from_db()
        self.assertFalse(job.is_active)
        Staff.objects.filter(pk=shop.staff.pk).update(role='OWNER')
        self.assertEqual(call('delete', '/me', shop.manager).data['error']['code'], 'OWNER_ACCOUNT')
        shop.merchant.status = 'REJECTED'
        shop.merchant.save()
        self.assertEqual(call('delete', '/me', shop.manager).status_code, 204)

    def test_first_admin_is_not_a_blocked_account(self):
        user = Shop.user(is_active=False)
        with self.assertRaises(CommandError):
            call_command('premier_admin', numero=user.phone, email='a@kado.test', stdout=StringIO())
        self.assertFalse(User.objects.filter(email='a@kado.test').exists())

    @override_settings(DEBUG=False)
    def test_unknown_address_answers_in_json(self):
        answer = self.client.get('/api/v1/nulle-part')
        self.assertEqual((answer.status_code, answer.json()['error']['code']), (404, 'NOT_FOUND'))
