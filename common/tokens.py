"""Jetons transportés dans les QR codes. Le contenu est chiffré : un tiers n'y lit rien.

- Émis par le serveur (T : ticket, R : cadeau) : « T2.<chiffré> ». AES-256-GCM chiffre et
  authentifie à la fois ; la clé ne quitte jamais le serveur.
- Émis par un appareil sans réseau (O : vente d'une caisse, C : code d'un client) :
  « O2.<identifiant + chiffré>.<signature> ». Chaque appareil a sa clé de chiffrement et sa
  clé de signature ECDSA P-256, dont le serveur ne connaît que la partie publique.

Le chiffrement cache le contenu. L'usage unique, lui, est garanti par la base de données :
un QR recopié à l'identique reste refusé la deuxième fois.
"""
import base64
import binascii
import json
import secrets

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

from .errors import KadoError

MAX_LENGTH = 1024
NONCE = 12
DEVICE_ID = 9  # octets, soit 12 caractères


def b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def _derive(secret, purpose):
    return HKDF(hashes.SHA256(), 32, salt=None, info=f'kado|{purpose}'.encode()).derive(secret.encode())


def device_encryption_key(device_id, secret=None):
    """Recalculée à la demande : la base ne contient aucune clé de chiffrement."""
    return _derive(secret or settings.TICKET_SECRET, f'appareil|{device_id}')


def _secrets():
    return filter(None, [settings.TICKET_SECRET, settings.TICKET_SECRET_PREVIOUS])


def _pack(payload):
    text = json.dumps(payload, separators=(',', ':')).encode()
    return text.ljust(-(-len(text) // 32) * 32)  # longueur arrondie : elle ne trahit pas le montant


def _aad(kind):
    # Le type est visible pour guider l'écran, mais authentifié : un cadeau ne peut pas devenir un ticket.
    return f'KADO2|{kind}'.encode()


def _open(box, keys, kind):
    for key in keys:
        try:
            payload = json.loads(AESGCM(key).decrypt(box[:NONCE], box[NONCE:], _aad(kind)))
        except (InvalidTag, ValueError):
            continue
        if isinstance(payload, dict):
            return payload
    raise KadoError('INVALID_TOKEN')


def _split(token, kind, parts):
    if not isinstance(token, str) or len(token) > MAX_LENGTH:
        raise KadoError('INVALID_TOKEN')
    pieces = token.split('.')
    if len(pieces) != parts or pieces[0] != f'{kind}2':
        raise KadoError('INVALID_TOKEN')
    try:
        return [b64decode(p) for p in pieces[1:]]
    except (ValueError, binascii.Error) as exc:
        raise KadoError('INVALID_TOKEN') from exc


def seal_server_token(kind, payload) -> str:
    nonce = secrets.token_bytes(NONCE)
    return f'{kind}2.{b64encode(nonce + AESGCM(_derive(settings.TICKET_SECRET, "serveur")).encrypt(nonce, _pack(payload), _aad(kind)))}'


def read_server_token(token, kind) -> dict:
    (box,) = _split(token, kind, 2)
    return _open(box, (_derive(s, 'serveur') for s in _secrets()), kind)


def token_kind(token):
    """Simple aiguillage : chaque branche vérifie ensuite son propre jeton."""
    return token[:1] if isinstance(token, str) and token[1:3] == '2.' else None


def load_public_key(raw: str):
    """Point P-256 non compressé (65 octets), le format de WebCrypto et des mobiles."""
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64decode(raw))


def read_device_token(token, kind, find_device):
    """Signature d'abord, contenu ensuite : rien n'est déchiffré pour un inconnu."""
    body, signature = _split(token, kind, 3)
    if len(signature) != 64 or len(body) <= DEVICE_ID + NONCE:
        raise KadoError('INVALID_TOKEN')
    device = find_device(b64encode(body[:DEVICE_ID]))
    if device is None:
        raise KadoError('INVALID_TOKEN')
    r, s = int.from_bytes(signature[:32]), int.from_bytes(signature[32:])
    try:
        load_public_key(device.public_key).verify(encode_dss_signature(r, s), f'KADO|{token.rpartition(".")[0]}'.encode(), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as exc:
        raise KadoError('INVALID_TOKEN') from exc
    if device.revoked_at:
        raise KadoError('DEVICE_REVOKED')
    return _open(body[DEVICE_ID:], (device_encryption_key(device.id, s) for s in _secrets()), kind), device
