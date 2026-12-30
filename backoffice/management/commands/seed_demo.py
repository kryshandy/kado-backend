import json
import random
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from activity.models import Event
from activity.services import summarize
from common.errors import KadoError
from ledger.credit import credit_ticket
from ledger.models import Card, Ticket
from loyalty.definition import DefinitionSerializer
from loyalty.engine import publish
from loyalty.models import Program, ProgramVersion
from loyalty.rules import display_text
from merchants.models import Merchant, Staff, Store
from reminders.models import ReminderSettings

# (exemple de règle, nom, secteur, couleur, statut, quartier de Yaoundé, position approximative)
SHOPS = [
    (0, 'Salon Élégance', 'coiffure', '#7B2D5F', 'ACTIVE', 'Bastos', 3.8895, 11.5117),
    (1, 'Marché Horizon', 'supermarché', '#016146', 'ACTIVE', 'Essos', 3.8710, 11.5410),
    (2, 'Jus Baobab', 'boissons', '#B8480F', 'ACTIVE', 'Mokolo', 3.8735, 11.5010),
    (3, 'Pharmacie du Rond-Point', 'pharmacie', '#1F4E79', 'PENDING', 'Centre-ville', 3.8660, 11.5180),
    (4, 'Chez Mama Ngono', 'restaurant', '#8A2B20', 'ACTIVE', 'Mvog-Ada', 3.8630, 11.5290),
    (5, 'Mode Bassa', 'boutique', '#5B4A9E', 'ACTIVE', 'Nlongkak', 3.8810, 11.5180),
    (6, 'Boulangerie du Rond-Point', 'autre', '#7A4B00', 'ACTIVE', 'Mvan', 3.8440, 11.5130),
]
SANS_PAUL = {'Mode Bassa', 'Boulangerie du Rond-Point'}  # Paul les trouve dans l'annuaire, sans en avoir la carte
MANAGER, CLIENT, ADMIN = '+237690000001', '+237690000002', '+237690000009'
ADMIN_EMAIL = 'equipe@kado.test'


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
        User.objects.create_user(ADMIN, first_name='Équipe', last_name='Kado', admin_role='SUPER_ADMIN', email=ADMIN_EMAIL)
        for index, name, sector, color, status, area, latitude, longitude in SHOPS:
            merchant = Merchant.objects.create(name=name, sector=sector, color=color, status=status, plan='BUSINESS' if index == 1 else 'FREE')
            store = Store.objects.create(merchant=merchant, name='Principal', address=area, latitude=latitude, longitude=longitude,
                                         phone=f'+23769000020{index}', hours='Lundi à samedi, 8 h à 19 h')
            # Un responsable par commerce, sauf Tabi qui tient le supermarché.
            owner = manager if index == 1 else User.objects.create_user(f'+23769000010{index}')
            Staff.objects.create(user=owner, merchant=merchant, store=store, role='OWNER', code='1001')
            definition = DefinitionSerializer(data=rules[index if index < 5 else 1]['definition'])
            definition.is_valid(raise_exception=True)
            publish(Program.objects.create(merchant=merchant), definition.validated_data, display_text(definition.validated_data), owner)
        self._history(paul)
        self._activity()
        self.stdout.write(f'Commerçant {MANAGER}, client {CLIENT}, équipe Kado {ADMIN_EMAIL}, sur /equipe.')
        self.stdout.write('Le code de connexion s’affiche dans le terminal du serveur.')

    def _history(self, paul):
        """Trente jours d'achats inventés, pour que les écrans ne soient pas vides."""
        draw, now = random.Random(1), timezone.now()  # tirage fixe : la même démonstration chez tout le monde
        ProgramVersion.objects.update(published_at=now - timedelta(days=40))
        clients = [paul] + [User.objects.create_user(f'+2376900002{i:02}') for i in range(24)]
        for merchant in Merchant.objects.filter(status='ACTIVE'):
            staff, store = merchant.staff.first(), merchant.stores.first()
            for days in range(30, 0, -1):
                for client in draw.sample(clients[1:] if merchant.name in SANS_PAUL else clients, draw.randint(1, 7)):
                    moment = now - timedelta(days=days, minutes=draw.randint(0, 300))
                    ticket = Ticket.objects.create(merchant=merchant, store=store, staff=staff, amount=draw.randrange(1500, 24000, 100),
                                                   occurred_at=moment, received_at=now, expires_at=now + timedelta(hours=1))
                    try:
                        credit_ticket(ticket.id, client)
                    except KadoError:
                        pass  # limite du jour ou règle du commerce : comme dans la vraie vie

    def _activity(self):
        """Rappels et passages inventés, pour des clients qui ont donné leur accord."""
        draw, now = random.Random(2), timezone.now()
        for card in Card.objects.filter(merchant__status='ACTIVE').select_related('client'):
            ReminderSettings.objects.get_or_create(user=card.client, defaults={'activity': True})
            for days in range(28, 0, -7):
                moment = now - timedelta(days=days, minutes=draw.randint(0, 600))
                kinds = ['APP_OPENED', 'REMINDER_SENT', *draw.choice([(), ('REMINDER_OPENED',), ('NEARBY_SENT',), ('NEARBY_SENT', 'NEARBY_OPENED')])]
                Event.objects.bulk_create(Event(id=uuid.UUID(int=draw.getrandbits(128)), user=card.client, kind=kind, source='APP', occurred_at=moment,
                                                merchant_id=None if kind == 'APP_OPENED' else card.merchant_id) for kind in kinds)
        summarize()
