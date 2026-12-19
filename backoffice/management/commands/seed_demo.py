import json
import random
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from common.errors import KadoError
from ledger.credit import credit_ticket
from ledger.models import Ticket
from loyalty.definition import DefinitionSerializer
from loyalty.engine import publish
from loyalty.models import Program, ProgramVersion
from loyalty.rules import display_text
from merchants.models import Merchant, Staff, Store

# (exemple de règle, nom, secteur, couleur, statut)
SHOPS = [
    (0, 'Salon Élégance', 'coiffure', '#7A2E5D', 'ACTIVE'),
    (1, 'Marché Horizon', 'supermarché', '#1F4E8C', 'ACTIVE'),
    (2, 'Jus Baobab', 'boissons', '#B8480F', 'ACTIVE'),
    (3, 'Pharmacie du Rond-Point', 'pharmacie', '#0B6E6A', 'PENDING'),
    (4, 'Chez Mama Ngono', 'restaurant', '#8A2B1D', 'ACTIVE'),
]
MANAGER, CLIENT, ADMIN = '+237690000001', '+237690000002', '+237690000009'


class Command(BaseCommand):
    help = 'Crée des commerces et des comptes fictifs pour essayer Kado'

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('Réservé au développement (DEBUG=true)')
        if User.objects.filter(phone=MANAGER).exists():
            self.stdout.write('Les données de démonstration existent déjà.')
            return
        rules = json.loads((settings.BASE_DIR / 'contrats' / 'regles.json').read_text('utf-8'))
        manager = User.objects.create_user(MANAGER, first_name='Serge', last_name='Tabi')
        paul = User.objects.create_user(CLIENT, first_name='Paul', last_name='Essomba')
        User.objects.create_user(ADMIN, first_name='Équipe', last_name='Kado', admin_role='SUPER_ADMIN')
        for index, name, sector, color, status in SHOPS:
            merchant = Merchant.objects.create(name=name, sector=sector, color=color, status=status, plan='BUSINESS' if index == 1 else 'FREE')
            store = Store.objects.create(merchant=merchant, name='Principal')
            # Un responsable par commerce, sauf Tabi qui tient le supermarché.
            owner = manager if index == 1 else User.objects.create_user(f'+23769000010{index}')
            Staff.objects.create(user=owner, merchant=merchant, store=store, role='OWNER', code='1001')
            definition = DefinitionSerializer(data=rules[index]['definition'])
            definition.is_valid(raise_exception=True)
            publish(Program.objects.create(merchant=merchant), definition.validated_data, display_text(definition.validated_data), owner)
        self._history(paul)
        self.stdout.write(f'Commerçant {MANAGER}, client {CLIENT}, équipe Kado {ADMIN}.')
        self.stdout.write('Le code de connexion s’affiche dans le terminal du serveur.')

    def _history(self, paul):
        """Trente jours d'achats inventés, pour que les écrans ne soient pas vides."""
        draw, now = random.Random(1), timezone.now()  # tirage fixe : la même démonstration chez tout le monde
        ProgramVersion.objects.update(published_at=now - timedelta(days=40))
        clients = [paul] + [User.objects.create_user(f'+2376900002{i:02}') for i in range(24)]
        for merchant in Merchant.objects.filter(status='ACTIVE'):
            staff, store = merchant.staff.first(), merchant.stores.first()
            for days in range(30, 0, -1):
                for client in draw.sample(clients, draw.randint(1, 7)):
                    moment = now - timedelta(days=days, minutes=draw.randint(0, 300))
                    ticket = Ticket.objects.create(merchant=merchant, store=store, staff=staff, amount=draw.randrange(1500, 24000, 100),
                                                   occurred_at=moment, received_at=now, expires_at=now + timedelta(hours=1))
                    try:
                        credit_ticket(ticket.id, client)
                    except KadoError:
                        pass  # limite du jour ou règle du commerce : comme dans la vraie vie
