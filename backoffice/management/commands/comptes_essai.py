import json
import random
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.essai import PHONES, TEAM_DOMAIN, trial_code
from accounts.models import User
from common.errors import KadoError
from ledger.credit import credit_ticket
from ledger.models import Ticket
from loyalty.definition import DefinitionSerializer
from loyalty.engine import publish
from loyalty.models import Program, ProgramVersion
from loyalty.rules import display_text
from merchants.models import Merchant, Staff, Store

# clé : (nom, secteur, couleur, statut, offre, exemple de règle, établissements)
SHOPS = {
    'marche': ('Marché Horizon (essai)', 'supermarché', '#016146', 'ACTIVE', 'BUSINESS', 1, [('Essos', 3.8710, 11.5410), ('Mokolo', 3.8735, 11.5010)]),
    'salon': ('Salon Élégance (essai)', 'coiffure', '#7B2D5F', 'ACTIVE', 'FREE', 0, [('Bastos', 3.8895, 11.5117)]),
    'pharmacie': ('Pharmacie du Centre (essai)', 'pharmacie', '#1F4E79', 'PENDING', 'FREE', 3, [('Centre-ville', 3.8660, 11.5180)]),
    'jus': ('Jus Baobab (essai)', 'boissons', '#B8480F', 'SUSPENDED', 'FREE', 2, [('Mvan', 3.8440, 11.5130)]),
}
# fin du numéro : (prénom, nom, ce que le compte montre, emplois)
PEOPLE = {
    '001': ('Awa', 'Ndiaye', 'Cliente avec des cartes, un cadeau et un historique', []),
    '002': ('Marie', 'Atangana', 'Caissière', [('marche', 'CASHIER', '1002')]),
    '003': ('Serge', 'Tabi', 'Propriétaire d’un commerce à deux établissements, gérant d’un second', [('marche', 'OWNER', '1001'), ('salon', 'MANAGER', '1002')]),
    '004': ('Nadège', 'Fotso', 'Gérante', [('marche', 'MANAGER', '1003')]),
    '005': ('Ibrahim', 'Bello', 'Chef de caisse', [('marche', 'SUPERVISOR', '1004')]),
    '006': ('Clarisse', 'Mbarga', 'Propriétaire, offre gratuite', [('salon', 'OWNER', '1001')]),
    '007': ('Joseph', 'Nkoulou', 'Propriétaire d’un commerce en attente d’accord', [('pharmacie', 'OWNER', '1001')]),
    '008': ('Aminata', 'Sali', 'Propriétaire d’un commerce suspendu', [('jus', 'OWNER', '1001')]),
    '009': ('Paul', 'Essomba', 'Client sans aucune carte', []),
}
TEAM = {
    '011': ('chef', 'SUPER_ADMIN'), '012': ('conformite', 'COMPLIANCE'), '013': ('support', 'SUPPORT'),
    '014': ('finance', 'FINANCE'), '015': ('lecture', 'READER'),
}


def _shop_id(key):
    return uuid.uuid5(uuid.NAMESPACE_DNS, f'{key}{TEAM_DOMAIN}')


class Command(BaseCommand):
    help = 'Avec COMPTES_ESSAI=true, crée les comptes d’essai manquants. Sinon, les ferme'

    @transaction.atomic
    def handle(self, *args, **options):
        users = User.objects.filter(Q(phone__startswith=PHONES) | Q(email__endswith=TEAM_DOMAIN))
        shops = Merchant.objects.filter(staff__role='OWNER', staff__user__in=users)
        if not settings.COMPTES_ESSAI:
            if users.filter(is_active=True).exists():
                Merchant.objects.filter(pk__in=list(shops.filter(status='ACTIVE').values_list('pk', flat=True))).update(status='CLOSED')
                users.update(is_active=False)
                self.stdout.write('Comptes d’essai fermés.')
            return
        if users.exists() and not users.filter(is_active=True).exists():  # tout avait été fermé : on rouvre
            users.update(is_active=True)
            Merchant.objects.filter(pk__in=list(shops.filter(status='CLOSED').values_list('pk', flat=True))).update(status='ACTIVE')
        new = [key for key in SHOPS if not Merchant.objects.filter(pk=_shop_id(key)).exists()]
        for key in new:
            self._shop(key)
        # Le reste n'est jamais remis à zéro : le serveur redémarre souvent, et un essai peut être en cours.
        for end, (first, last, _, jobs) in PEOPLE.items():
            user, created = User.objects.get_or_create(phone=PHONES + end, defaults={'first_name': first, 'last_name': last})
            for key, role, code in jobs if created else []:
                Staff.objects.update_or_create(merchant_id=_shop_id(key), code=code, defaults={
                    'user': user, 'role': role, 'is_active': True, 'store': Store.objects.filter(merchant_id=_shop_id(key)).order_by('name').first()})
        for end, (name, role) in TEAM.items():
            User.objects.get_or_create(phone=PHONES + end, defaults={'first_name': name.capitalize(), 'last_name': 'Essai', 'email': name + TEAM_DOMAIN, 'admin_role': role})
        for key in new:
            self._rule(key)
        self._history([key for key in new if SHOPS[key][3] == 'ACTIVE'])
        self._describe()

    def _shop(self, key):
        name, sector, color, status, plan, _, stores = SHOPS[key]
        merchant = Merchant.objects.create(id=_shop_id(key), name=name, sector=sector, color=color, status=status, plan=plan)
        for area, latitude, longitude in stores:
            Store.objects.create(merchant=merchant, name=area, address=area, latitude=latitude, longitude=longitude, hours='Lundi à samedi, 8 h à 19 h')

    def _rule(self, key):
        example = json.loads((settings.BASE_DIR / 'contrats' / 'regles.json').read_text('utf-8'))[SHOPS[key][5]]
        definition = DefinitionSerializer(data=example['definition'])
        definition.is_valid(raise_exception=True)
        program = Program.objects.create(merchant_id=_shop_id(key))
        publish(program, definition.validated_data, display_text(definition.validated_data), Staff.objects.get(merchant_id=_shop_id(key), role='OWNER').user)
        ProgramVersion.objects.filter(program=program).update(published_at=timezone.now() - timedelta(days=40))

    def _history(self, keys):
        """Des achats inventés, pour que les écrans ne soient pas vides. Awa : un cadeau au salon, trois tampons au marché."""
        draw, now = random.Random(1), timezone.now()
        others = [User.objects.get_or_create(phone=f'{PHONES}1{i:02}')[0] for i in range(8)] if keys else []
        awa = User.objects.get(phone=PHONES + '001')
        for key in keys:
            merchant = Merchant.objects.get(pk=_shop_id(key))
            staff, store = merchant.staff.order_by('-code').first(), merchant.stores.order_by('name').first()
            sales = [(awa, days) for days in ((20, 14, 9, 4) if key == 'salon' else (17, 11, 5))]
            sales += [(client, days) for client in others for days in draw.sample(range(1, 30), draw.randint(1, 4))]
            for client, days in sorted(sales, key=lambda sale: -sale[1]):
                ticket = Ticket.objects.create(merchant=merchant, store=store, staff=staff, amount=draw.randrange(13_000, 24_000, 500),
                                               occurred_at=now - timedelta(days=days), received_at=now, expires_at=now + timedelta(hours=1))
                try:
                    credit_ticket(ticket.id, client)
                except KadoError:
                    pass  # règle du commerce : comme dans la vraie vie

    def _describe(self):
        self.stdout.write(f'Comptes d’essai prêts. Code des numéros : {trial_code(PHONES)}. Code de l’équipe, sur /equipe : {trial_code(TEAM_DOMAIN)}.')
