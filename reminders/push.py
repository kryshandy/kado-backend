"""Envoi vers un navigateur, par la norme Web Push : le contenu est chiffré pour lui seul."""
import json
import logging
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

from common.tokens import b64decode, b64encode, load_public_key

logger = logging.getLogger('kado')

# Services des navigateurs. Sans cette liste, un compte pourrait faire appeler n'importe quelle adresse par le serveur.
HOSTS = ('fcm.googleapis.com', 'updates.push.services.mozilla.com', 'web.push.apple.com')
SUFFIXES = ('.push.apple.com', '.notify.windows.com')
DAY = 24 * 3600


def is_push_service(url):
    parts = urlsplit(url)
    host = parts.hostname or ''
    return parts.scheme == 'https' and parts.port in (None, 443) and not parts.username and (host in HOSTS or host.endswith(SUFFIXES))


def _raw(public):
    return public.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _private_key():
    return ec.derive_private_key(int.from_bytes(b64decode(settings.PUSH_PRIVATE_KEY)), ec.SECP256R1())


def new_key():
    return b64encode(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32))


def public_key():
    """Donnée au navigateur pour qu'il n'accepte que nos messages. Vide : notifications du site non réglées."""
    return b64encode(_raw(_private_key().public_key())) if settings.PUSH_PRIVATE_KEY else None


def encrypt(text, p256dh, auth, sender=None, salt=None):
    """RFC 8291 : seul le navigateur abonné peut lire le message, pas le service qui le transporte."""
    sender, salt = sender or ec.generate_private_key(ec.SECP256R1()), salt or os.urandom(16)
    receiver, public = load_public_key(p256dh), _raw(sender.public_key())
    secret = HKDF(hashes.SHA256(), 32, b64decode(auth), b'WebPush: info\0' + b64decode(p256dh) + public).derive(sender.exchange(ec.ECDH(), receiver))
    key = HKDF(hashes.SHA256(), 16, salt, b'Content-Encoding: aes128gcm\0').derive(secret)
    nonce = HKDF(hashes.SHA256(), 12, salt, b'Content-Encoding: nonce\0').derive(secret)
    header = salt + (4096).to_bytes(4) + bytes([len(public)]) + public
    return header + AESGCM(key).encrypt(nonce, text.encode() + b'\2', None)


def _authorization(endpoint):
    """RFC 8292 : prouve au service que le message vient du serveur auquel le navigateur s'est abonné."""
    parts = urlsplit(endpoint)
    claims = {'aud': f'{parts.scheme}://{parts.netloc}', 'exp': int(time.time()) + DAY // 2, 'sub': settings.PUSH_CONTACT}
    body = '.'.join(b64encode(json.dumps(p, separators=(',', ':')).encode()) for p in ({'typ': 'JWT', 'alg': 'ES256'}, claims))
    r, s = decode_dss_signature(_private_key().sign(body.encode(), ec.ECDSA(hashes.SHA256())))
    return f'vapid t={body}.{b64encode(r.to_bytes(32) + s.to_bytes(32))}, k={public_key()}'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None  # une redirection contournerait la liste des services permis


_opener = urllib.request.build_opener(_NoRedirect)


def send(subscription, message):
    """Vrai si le message est parti. Un navigateur qui a retiré son accord est oublié."""
    text = json.dumps({k: message[k] for k in ('title', 'body', 'path', 'merchantId')}, ensure_ascii=False)
    request = urllib.request.Request(subscription.endpoint, encrypt(text, subscription.p256dh, subscription.auth), {
        'Authorization': _authorization(subscription.endpoint), 'Content-Encoding': 'aes128gcm',
        'Content-Type': 'application/octet-stream', 'TTL': str(DAY // 2),
    })
    try:
        with _opener.open(request, timeout=10):
            return True
    except urllib.error.HTTPError as error:
        if error.code in (404, 410):
            subscription.delete()
        else:
            logger.warning('Notification refusée : %s', error.code)
    except OSError:
        logger.warning('Service de notification injoignable')
    return False
