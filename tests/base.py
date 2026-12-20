import json
import os
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from common.tokens import b64decode, b64encode
from loyalty.models import Program, ProgramVersion
from merchants.models import Merchant, Staff


class FakeDevice:
    """Ce que font la caisse et le téléphone : une clé privée locale, des jetons signés."""

    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = b64encode(self.key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
        self.id = self.secret = None

    def sign(self, typ, **payload):
        nonce = os.urandom(12)
        box = AESGCM(self.secret).encrypt(nonce, json.dumps(payload).encode(), f'KADO2|{typ}'.encode())
        body = f'{typ}2.{b64encode(b64decode(self.id) + nonce + box)}'
        r, s = decode_dss_signature(self.key.sign(f'KADO|{body}'.encode(), ec.ECDSA(hashes.SHA256())))
        return f'{body}.{b64encode(r.to_bytes(32) + s.to_bytes(32))}'

    def accept(self, answer):
        self.id, self.secret = answer['deviceId'], b64decode(answer['encryptionKey'])
        return self


def ago(hours=0):
    return int(time.time() - hours * 3600)


class Shop:
    """Un commerce prêt à l'emploi, avec une règle publiée il y a 5 jours."""

    _phone = 600_000_000

    @classmethod
    def user(cls, **extra):
        cls._phone += 1
        return User.objects.create_user(f'+237{cls._phone}', **extra)

    def __init__(self, per_day=1, threshold=5, counter=None):
        self.merchant = Merchant.objects.create(name='Marché Test', sector='supermarché', status='ACTIVE')
        self.manager = self.user()
        self.staff = Staff.objects.create(user=self.manager, merchant=self.merchant, role='MANAGER', code='1042')
        self.program = Program.objects.create(merchant=self.merchant, status='ACTIVE')
        self.definition = {
            'name': 'Fidélité', 'counter': counter or {'type': 'STAMPS', 'unit': 'achat'},
            'conditions': {'minAmount': 0, 'daysOfWeek': [1, 2, 3, 4, 5, 6, 7], 'timeWindows': [], 'storeIds': []},
            'tiers': [{'threshold': threshold, 'reward': {'type': 'GIFT', 'value': None, 'label': 'un cadeau', 'maxDiscountAmount': None, 'validDays': 30}}],
            'cycle': 'RESET', 'limits': {'maxCreditsPerClientPerDay': per_day, 'maxPointsPerTransaction': None},
        }
        self.publish(1, days_ago=5)

    def publish(self, number, days_ago, **changes):
        ProgramVersion.objects.create(program=self.program, number=number, definition={**self.definition, **changes}, display_text='x',
                                      published_by=self.manager, published_at=timezone.now() - timezone.timedelta(days=days_ago))

    def ticket(self, amount=5000):
        return call('post', '/cashier/tickets', self.manager, {'amount': amount}).data['token']

    def terminal(self):
        return register('/merchant/terminals', self.manager)


def call(method, path, user=None, data=None, **headers):
    client = APIClient()
    if user:
        user.in_team_session = bool(user.admin_role)  # les vraies connexions sont dans test_team_login
        client.force_authenticate(user)
    return getattr(client, method)(f'/api/v1{path}', data, format='json', headers=headers)


def register(path, user):
    device = FakeDevice()
    return device.accept(call('post', path, user, {'publicKey': device.public, 'label': 'Appareil de test'}).data)


def code(response):
    return response.data['error']['code']
