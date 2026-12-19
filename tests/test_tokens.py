import json
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from common.errors import KadoError
from common.tokens import b64decode, b64encode, device_encryption_key, read_device_token, read_server_token, seal_server_token


class ServerTokenTest(SimpleTestCase):
    def test_accepts_current_and_previous_key(self):
        token = seal_server_token('T', {'id': 'x'})
        with override_settings(TICKET_SECRET='n' * 40, TICKET_SECRET_PREVIOUS=settings.TICKET_SECRET):
            self.assertEqual(read_server_token(token, 'T'), {'id': 'x'})

    def test_says_nothing_to_a_stranger(self):
        small, big = (seal_server_token('T', {'id': 'secret', 'a': a}) for a in (500, 1_000_000))
        self.assertNotIn(b'secret', b64decode(small[3:]))
        self.assertEqual(len(small), len(big))
        self.assertNotEqual(seal_server_token('T', {'id': 'x'}), seal_server_token('T', {'id': 'x'}))

    def test_refuses_everything_else(self):
        token = seal_server_token('T', {'id': 'x'})
        box = bytearray(b64decode(token[3:]))
        box[20] ^= 1
        bad = {
            'un bit modifié': 'T2.' + b64encode(box), 'un cadeau': seal_server_token('R', {'id': 'x'}),
            'cadeau déguisé en ticket': 'T' + seal_server_token('R', {'id': 'x'})[1:],
            'autre clé': 'T2.' + b64encode(bytes(80)), 'trop court': 'T2.AA', 'texte': 'bonjour', 'vide': '',
            'illisible': 'T2.é', 'trop long': 'T2.' + 'a' * 2000, 'pas du texte': None,
        }
        for name, value in bad.items():
            with self.subTest(name), self.assertRaises(KadoError) as caught:
                read_server_token(value, 'T')
            self.assertEqual(caught.exception.code, 'INVALID_TOKEN')


class SharedTicketTest(SimpleTestCase):
    def test_shared_example(self):
        example = json.loads((Path(__file__).parents[1] / 'contrats' / 'ticket-hors-ligne.json').read_text('utf-8'))
        device = SimpleNamespace(id=example['appareil'], public_key=example['clePublique'], revoked_at=None)
        with override_settings(TICKET_SECRET=example['secretDeTest']):
            self.assertEqual(b64encode(device_encryption_key(device.id)), example['cleChiffrement'])
            payload, _ = read_device_token(example['jeton'], 'O', lambda device_id: device if device_id == device.id else None)
        self.assertEqual(payload, example['contenu'])
