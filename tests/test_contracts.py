"""Le serveur tient-il ce qu'il a promis au web et au mobile ? Voir contrats/README.md."""
import json
import os
from uuid import uuid4

from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.renderers import JSONRenderer

from accounts.models import User
from activity.models import Event
from activity.services import summarize
from backoffice.models import Alert
from common.contracts import FOLDER, build, dump, read, shape
from loyalty.models import ProgramVersion
from merchants.models import Store

from .base import Shop, ago, call, register


class ApiContractTest(SimpleTestCase):
    def test_api_json_matches_the_code(self):
        self.assertEqual(read('api.json'), json.loads(dump(build())), 'Lancez « manage.py contrats »')


@override_settings(PUSH_PRIVATE_KEY='')  # même réponse, que l'ordinateur ait une clé ou non
class ResponsesTest(TestCase):
    """Rejoue une petite histoire, puis compare la forme de chaque réponse à contrats/reponses.json.

    Forme changée volontairement : relancer avec KADO_ECRIRE_CONTRATS=1, puis « manage.py contrats »,
    puis les tests du web et du mobile, qui affichent leurs écrans avec ces réponses.
    """

    maxDiff = None

    def test_responses_keep_their_shape(self):
        found = self._story()
        if os.environ.get('KADO_ECRIRE_CONTRATS'):
            (FOLDER / 'reponses.json').write_text(dump(found), 'utf-8', newline='\n')
        self.assertEqual(shape(found), shape(read('reponses.json')))

    def _story(self):
        shop = Shop(per_day=20, threshold=2)
        owner, merchant = shop.manager, shop.merchant
        merchant.name, merchant.plan = 'Marché Horizon', 'BUSINESS'
        merchant.save()
        shop.staff.role = 'OWNER'
        shop.staff.save()
        store = Store.objects.create(merchant=merchant, name='Essos', address='Rond-point Essos', latitude='3.871', longitude='11.541', phone='+237699000001', hours='Lundi à samedi, 8 h à 19 h')
        ProgramVersion.objects.update(display_text='Après 2 achats : un cadeau.')
        User.objects.filter(pk=owner.pk).update(first_name='Serge', last_name='Tabi')
        client = Shop.user(first_name='Awa', last_name='Ngo', birth_date='1995-03-14', sex='F')
        admin = Shop.user(first_name='Équipe', last_name='Kado', admin_role='SUPER_ADMIN', email='equipe@kado.test')
        for user in (owner, client, admin):
            user.refresh_from_db()
        answers = {}

        def do(user, method, path, data=None):
            response = call(method, path, user, data)
            self.assertLess(response.status_code, 300, f'{method} {path} : {response.data}')
            return response

        def keep(user, who, method, path, data=None, name=None):
            response = do(user, method, path, data)
            # Passe par le JSON, comme sur le réseau : dates et identifiants deviennent du texte.
            answers[f'{who} {method.upper()} {name or path}'] = json.loads(JSONRenderer().render(response.data))
            return response.data

        ticket = keep(owner, 'commerce', 'post', '/cashier/tickets', {'amount': 5000})
        keep(owner, 'commerce', 'get', f'/cashier/tickets/{ticket["ticketId"]}', name='/cashier/tickets/{}')
        first = keep(client, 'client', 'post', '/scan', {'token': ticket['token']})
        keep(owner, 'commerce', 'get', f'/cashier/tickets/{ticket["ticketId"]}', name='/cashier/tickets/{} (scanné)')
        unlocked = do(client, 'post', '/scan', {'token': shop.ticket()}).data['unlocked']
        till, phone = register('/merchant/terminals', owner), register('/me/devices', client)
        keep(owner, 'commerce', 'post', '/cashier/sync', {'sales': [
            {'sale': till.sign('O', n=1, a=5000, t=ago(1), s='1042'), 'client': phone.sign('C', t=ago(1))}]})
        keep(owner, 'commerce', 'post', '/merchant/api-keys', {'storeId': str(store.id), 'label': 'Caisse Essos'})
        do(owner, 'post', f'/merchant/transactions/{first["transactionId"]}/reverse', {'reason': 'Montant tapé deux fois'})
        Alert.objects.create(merchant=merchant, kind='SAME_CASHIER', details={'matricule': '1042', 'clientNumber': 12, 'achats': 6, 'jours': 3})
        sharing = f'/me/shops/{merchant.id}/sharing'
        do(client, 'patch', sharing, {'FIRST_NAME': True, 'PHONE': True, 'BIRTHDAY': True, 'SEX': True})

        do(client, 'patch', '/me/reminders', {'enabled': True, 'frequency': 'DAILY', 'allShops': True, 'activity': True})
        keep(client, 'client', 'post', '/me/activity', {'source': 'APP', 'events': [{'id': str(uuid4()), 'kind': 'REMINDER_SENT', 'at': timezone.now().isoformat(), 'merchantId': str(merchant.id)}]})
        for _ in range(5):
            other = Shop.user()
            Event.objects.create(id=uuid4(), user=other, merchant=merchant, kind='REMINDER_SENT', source='APP', occurred_at=timezone.now())
        summarize()
        for path in ('/me', '/me/cards', '/me/history', '/me/devices', '/me/reminders', '/shops'):
            keep(client, 'client', 'get', path)
        keep(client, 'client', 'get', sharing, name='/me/shops/{}/sharing')
        keep(client, 'client', 'post', f'/me/rewards/{unlocked[0]["id"]}/show', name='/me/rewards/{}/show')
        code = do(client, 'post', f'/me/rewards/{unlocked[0]["id"]}/show').data['token']
        reserved = keep(owner, 'commerce', 'post', '/cashier/rewards', {'token': code})
        keep(owner, 'commerce', 'get', f'/cashier/rewards/{reserved["rewardId"]}', name='/cashier/rewards/{}')
        for path in ('/me', '/merchant', '/merchant/statistics', '/merchant/activity', '/merchant/stores', '/merchant/team', '/merchant/transactions',
                     '/merchant/clients', '/merchant/programs', '/merchant/terminals', '/merchant/api-keys'):
            keep(owner, 'commerce', 'get', path)
        for path in ('/me', '/admin/overview', '/admin/activity', '/admin/merchants', '/admin/transactions', '/admin/alerts', '/admin/devices',
                     '/admin/team', '/admin/api-keys', '/admin/audit'):
            keep(admin, 'admin', 'get', path)
        keep(admin, 'admin', 'post', '/admin/clients/search', {'phone': client.phone, 'reason': 'A perdu son téléphone'})
        keep(owner, 'commerce', 'post', '/cashier/credits', {'id': str(uuid4()), 'amount': 2000, 'client': phone.sign('C', t=ago())})
        answers['commerce POST /merchant/api-keys']['secret'] = 'kado_exemple'  # aucune vraie clé dans un fichier publié
        return answers
