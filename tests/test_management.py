from django.test import TestCase
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from ledger.models import Counter
from merchants.models import Merchant, Staff

from .base import Shop, call, code


class ReversalTest(TestCase):
    def test_reversal_restores_counter_and_cancels_reward(self):
        shop, client = Shop(per_day=5, threshold=2), Shop.user()
        scans = [call('post', '/scan', client, {'token': shop.ticket()}).data for _ in range(2)]
        path = f'/merchant/transactions/{scans[1]["transactionId"]}/reverse'
        reason = {'reason': 'Montant tapé avec un zéro de trop'}
        self.assertEqual(call('post', path, Shop().manager, reason).status_code, 404)
        self.assertEqual(call('post', path, shop.manager, reason).status_code, 204)
        self.assertEqual(Counter.objects.get(card__client=client).value, 1)  # comme avant l'achat annulé
        self.assertEqual(call('get', '/me/cards', client).data[0]['rewards'], [])
        self.assertEqual(code(call('post', path, shop.manager, reason)), 'ALREADY_REVERSED')
        self.assertEqual([t['kind'] for t in call('get', '/me/history', client).data['results']], ['REVERSAL', 'GAIN', 'GAIN'])
        shop = call('get', '/me/cards', client).data[0]['merchant']['id']
        self.assertEqual(call('get', f'/me/history?merchant={shop}', client).data['count'], 3)
        self.assertEqual(call('get', '/me/history?merchant=nimporte', client).status_code, 400)

    def test_used_reward_blocks_reversal_and_day_limit_is_given_back(self):
        shop, client = Shop(per_day=1, threshold=1), Shop.user()
        first = call('post', '/scan', client, {'token': shop.ticket()}).data
        path, reason = f'/merchant/transactions/{first["transactionId"]}/reverse', {'reason': 'Erreur de caisse constatée'}
        self.assertEqual(code(call('post', '/scan', client, {'token': shop.ticket()})), 'LIMIT_REACHED')
        self.assertEqual(call('post', path, shop.manager, reason).status_code, 204)
        second = call('post', '/scan', client, {'token': shop.ticket()})
        self.assertEqual(second.status_code, 200)
        token = call('post', f'/me/rewards/{second.data["unlocked"][0]["id"]}/show', client).data['token']
        call('post', '/cashier/rewards', shop.manager, {'token': token})
        path = f'/merchant/transactions/{second.data["transactionId"]}/reverse'
        self.assertEqual(code(call('post', path, shop.manager, reason)), 'REWARD_ALREADY_USED')


class ShopManagementTest(TestCase):
    def test_signup_to_first_point(self):
        owner, admin, client = Shop.user(), Shop.user(admin_role='SUPER_ADMIN'), Shop.user()
        shop = call('post', '/merchants', owner, {'name': 'Chez Ada', 'sector': 'restaurant', 'address': 'Essos'}).data
        self.assertEqual(code(call('post', '/merchants', owner, {'name': 'Encore', 'sector': 'autre'})), 'ALREADY_EXISTS')
        definition = Shop().definition
        program = call('post', '/merchant/programs', owner, definition)
        self.assertEqual(program.status_code, 201)
        self.assertEqual(code(call('post', '/merchant/programs', owner, {**definition, 'name': 'Une autre'})), 'PLAN_LIMIT')
        self.assertEqual(code(call('post', '/cashier/tickets', owner, {'amount': 1000})), 'MERCHANT_UNAVAILABLE')
        call('post', f'/admin/merchants/{shop["id"]}/status', admin, {'status': 'ACTIVE', 'reason': 'Téléphone et position vérifiés'})
        self.assertIn('Chez Ada', [s['name'] for s in call('get', '/shops').data])
        added_card = call('post', '/me/cards', client, {'merchantId': shop['id']})
        self.assertEqual((added_card.status_code, added_card.data['newCard']), (200, True))
        # La règle se voit avant le premier achat.
        self.assertEqual([(p['value'], p['next']) for p in call('get', '/me/cards', client).data[0]['programs']], [(0, definition['tiers'][0]['threshold'])])
        token = call('post', '/cashier/tickets', owner, {'amount': 1000}).data['token']
        self.assertEqual(call('post', '/scan', client, {'token': token}).status_code, 200)
        changed = call('put', f'/merchant/programs/{program.data["id"]}', owner, {**definition, 'name': 'Version 2'}).data
        self.assertEqual((changed['version'], changed['definition']['name']), (2, 'Version 2'))
        stats = call('get', '/merchant/statistics', owner).data
        self.assertEqual((stats['purchases'], stats['revenue'], stats['perDay'][-1]['purchases'], len(stats['perDay'])), (1, 1000, 1, 30))

    def test_cashier_can_check_ticket_status(self):
        shop = Shop()
        other = Shop()
        client = Shop.user()
        created = call('post', '/cashier/tickets', shop.manager, {'amount': 1000})
        self.assertEqual(created.status_code, 201)
        ticket_id = created.data['ticketId']

        before = call('get', f'/cashier/tickets/{ticket_id}', shop.manager)
        self.assertEqual((before.status_code, before.data['ticketId'], before.data['used']), (200, ticket_id, False))

        scan = call('post', '/scan', client, {'token': created.data['token']})
        self.assertEqual(scan.status_code, 200)

        after = call('get', f'/cashier/tickets/{ticket_id}', shop.manager)
        self.assertEqual((after.status_code, after.data['used'], after.data['programs'][0]['gained']), (200, True, 1))
        self.assertTrue(after.data['client'].startswith('Client n°'))  # rien partagé : la caisse ne voit qu'un numéro
        self.assertEqual(code(call('delete', f'/cashier/tickets/{ticket_id}', shop.manager)), 'TICKET_USED')

        denied = call('get', f'/cashier/tickets/{ticket_id}', other.manager)
        self.assertEqual(code(denied), 'NOT_FOUND')

    def test_cashier_can_cancel_a_ticket(self):
        shop, other = Shop(), Shop()
        created = call('post', '/cashier/tickets', shop.manager, {'amount': 1000}).data
        path = f'/cashier/tickets/{created["ticketId"]}'
        self.assertEqual(code(call('delete', path, other.manager)), 'NOT_FOUND')
        self.assertEqual(call('delete', path, shop.manager).status_code, 204)
        self.assertEqual(code(call('post', '/scan', Shop.user(), {'token': created['token']})), 'TICKET_EXPIRED')

    def test_cashier_follows_the_gift_until_the_client_confirms(self):
        shop, other, client = Shop(threshold=1), Shop(), Shop.user()
        gift = call('post', '/scan', client, {'token': shop.ticket()}).data['unlocked'][0]['id']
        path = f'/cashier/rewards/{gift}'
        shown = call('post', f'/me/rewards/{gift}/show', client).data['token']
        call('post', '/cashier/rewards', shop.manager, {'token': shown})
        self.assertEqual(call('get', path, shop.manager).data['status'], 'RESERVED')
        call('post', f'/me/rewards/{gift}/confirm', client)
        self.assertEqual(call('get', path, shop.manager).data['status'], 'USED')
        self.assertEqual(code(call('get', path, other.manager)), 'NOT_FOUND')

    def test_store_shows_its_phone_and_hours(self):
        shop = Shop()
        shop.staff.role = 'OWNER'
        shop.staff.save()
        store = call('post', '/merchant/stores', shop.manager, {'name': 'Essos', 'phone': '6 99 00 00 01', 'hours': 'Lundi à samedi, 8 h à 19 h'})
        self.assertEqual((store.status_code, store.data['phone']), (201, '+237699000001'))
        self.assertEqual(call('patch', f'/merchant/stores/{store.data["id"]}', shop.manager, {'phone': '12'}).status_code, 400)
        self.assertEqual(call('patch', f'/merchant/stores/{store.data["id"]}', shop.manager, {'phone': ''}).data['phone'], '')
        shown = next(s for s in call('get', '/shops').data if s['id'] == str(shop.merchant.id) or s['id'] == shop.merchant.id)
        self.assertEqual((shown['stores'][0]['hours'], shown['gifts']), ('Lundi à samedi, 8 h à 19 h', ['un cadeau']))

    def test_team_rules(self):
        shop = Shop()
        def add(who, role, phone='699000001'):
            return call('post', '/merchant/team', who, {'phone': phone, 'firstName': 'Marie', 'role': role})
        self.assertEqual(add(shop.manager, 'OWNER').status_code, 403)  # un gérant ne crée pas de propriétaire
        added = add(shop.manager, 'CASHIER')
        self.assertEqual((added.status_code, added.data['code']), (201, '1043'))
        self.assertEqual(code(add(shop.manager, 'CASHIER')), 'ALREADY_EXISTS')
        self.assertEqual(code(add(shop.manager, 'CASHIER', '699000002')), 'PLAN_LIMIT')
        marie = User.objects.get(phone='+237699000001')
        for path in ('/merchant/team', '/merchant/clients', '/merchant/statistics', '/merchant/transactions'):
            self.assertEqual(call('get', path, marie).status_code, 403, path)
        self.assertEqual(call('patch', f'/merchant/team/{shop.staff.id}', shop.manager, {'role': 'CASHIER'}).status_code, 403)
        self.assertEqual(call('patch', f'/merchant/team/{added.data["id"]}', Shop().manager, {'isActive': False}).status_code, 404)
        call('patch', f'/merchant/team/{added.data["id"]}', shop.manager, {'isActive': False})
        self.assertEqual(call('post', '/cashier/tickets', marie, {'amount': 100}).status_code, 403)

    def test_second_store_needs_business(self):
        shop = Shop()
        Staff.objects.update(role='OWNER')
        self.assertEqual(call('post', '/merchant/stores', shop.manager, {'name': 'Essos'}).status_code, 201)
        self.assertEqual(code(call('post', '/merchant/stores', shop.manager, {'name': 'Bastos'})), 'PLAN_LIMIT')
        Merchant.objects.update(plan='BUSINESS')
        self.assertEqual(call('post', '/merchant/stores', shop.manager, {'name': 'Bastos'}).status_code, 201)


class KadoTeamTest(TestCase):
    def test_support_sees_masked_client_and_can_block_phone(self):
        support = Shop.user(admin_role='SUPPORT')
        client = Shop.user(first_name='Paul', last_name='Essomba')
        from .base import register
        phone = register('/me/devices', client)
        found = call('post', '/admin/clients/search', support, {'phone': client.phone, 'reason': 'A perdu son téléphone'}).data
        self.assertEqual(found['name'], 'P•••• E••••')
        reason = {'reason': 'Vol déclaré par le client'}
        self.assertEqual(call('post', f'/admin/devices/{phone.id}/revoke', support, reason).status_code, 204)
        till = Shop().terminal()
        self.assertEqual(call('post', f'/admin/devices/{till.id}/revoke', support, reason).status_code, 403)
        for path in ('/admin/team', '/admin/audit', '/admin/alerts', '/admin/devices'):
            self.assertEqual(call('get', path, support).status_code, 403, path)

    def test_super_admin_everything_but_self(self):
        boss, other = Shop.user(admin_role='SUPER_ADMIN'), Shop.user()
        for path in ('overview', 'merchants', 'transactions', 'alerts', 'devices', 'team', 'audit'):
            self.assertEqual(call('get', f'/admin/{path}', boss).status_code, 200, path)
        role = {'role': 'FINANCE', 'reason': 'Arrivée dans l’équipe'}
        self.assertEqual(call('post', '/admin/team', boss, {**role, 'phone': other.phone, 'email': 'finance@kado.test'}).status_code, 204)
        self.assertEqual(call('post', '/admin/team', boss, {**role, 'phone': boss.phone}).status_code, 403)

    def test_client_manages_devices_and_exports_data(self):
        from .base import register
        shop, client = Shop(), Shop.user(first_name='Paul')
        phone = register('/me/devices', client)
        RefreshToken.for_user(client)
        self.assertEqual(call('post', f'/me/devices/{phone.id}/revoke', Shop.user()).status_code, 404)
        self.assertEqual(call('post', f'/me/devices/{phone.id}/revoke', client).status_code, 204)
        self.assertIsNotNone(call('get', '/me/devices', client).data[0]['revokedAt'])
        self.assertTrue(BlacklistedToken.objects.filter(token__user=client).exists())  # session du téléphone perdu fermée
        call('post', '/scan', client, {'token': shop.ticket()})
        export = call('get', '/me/export', client).data
        self.assertEqual((export['profil']['firstName'], len(export['achats']), len(export['cartes'])), ('Paul', 1, 1))

    def test_account_deletion_keeps_shop_accounts(self):
        shop, client = Shop(), Shop.user(first_name='Paul')
        call('post', '/scan', client, {'token': shop.ticket()})
        old = client.phone
        Staff.objects.filter(pk=shop.staff.pk).update(role='OWNER')
        self.assertEqual(call('delete', '/me', shop.manager).status_code, 403)
        self.assertEqual(call('delete', '/me', client).status_code, 204)
        self.assertFalse(User.objects.filter(phone=old).exists())
        self.assertEqual(call('get', '/merchant/statistics', shop.manager).data['purchases'], 1)


class WebSessionTest(TestCase):
    def test_refresh_for_a_vanished_account(self):
        user = Shop.user()
        token = str(RefreshToken.for_user(user))
        OutstandingToken.objects.all().delete()
        user.delete()
        self.assertEqual(call('post', '/auth/refresh', data={'refresh': token}).status_code, 401)

    def test_refresh_token_only_in_cookie(self):
        from unittest.mock import patch

        from django.core.cache import cache
        cache.clear()
        with patch('accounts.sms.ConsoleSms.send') as sms:
            self.client.post('/api/v1/auth/code', {'phone': '691234568'}, 'application/json')
        answer = self.client.post('/api/v1/auth/login', {'phone': '691234568', 'code': sms.call_args[0][1][:6]}, 'application/json', headers={'X-Kado-Client': 'web'})
        self.assertNotIn('refresh', answer.json())
        cookie = answer.cookies['kado_refresh']
        self.assertTrue(cookie['httponly'] and cookie['samesite'] == 'Strict')
        self.assertIn('access', self.client.post('/api/v1/auth/refresh', {}, 'application/json').json())
        self.client.post('/api/v1/auth/logout', {}, 'application/json')
        self.assertEqual(self.client.post('/api/v1/auth/refresh', {}, 'application/json').status_code, 401)
