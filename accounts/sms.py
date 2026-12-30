import json
import logging
import urllib.error
import urllib.request
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger('kado')


class ConsoleSms:
    """Développement : le message s'affiche dans le terminal du serveur."""

    def send(self, phone, text):
        logger.warning('SMS vers %s : %s', phone, text)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # la clé et le numéro ne partent jamais vers une autre adresse


_opener = urllib.request.build_opener(_NoRedirect)


def _fill(value, words):
    if isinstance(value, dict):
        return {k: _fill(v, words) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, words) for v in value]
    if isinstance(value, str):
        for word, content in words.items():
            value = value.replace(word, content)
    return value


class HttpSms:
    """Tout fournisseur qui reçoit un message par une requête HTTPS. Seul le .env change d'un fournisseur à l'autre.

    Dans SMS_BODY, {phone} devient +2376…, {number} devient 2376… et {text} devient le message.
    """

    def send(self, phone, text):
        if not settings.SMS_URL.startswith('https://'):
            raise ImproperlyConfigured('SMS_URL : une adresse https est obligatoire')
        # Le modèle est lu avant d'être rempli : un guillemet dans le message ne peut pas le casser.
        body = _fill(json.loads(settings.SMS_BODY), {'{phone}': phone, '{number}': phone.lstrip('+'), '{text}': text})
        form = settings.SMS_FORMAT == 'form'
        headers = {'Content-Type': 'application/x-www-form-urlencoded' if form else 'application/json', 'Accept': 'application/json', 'User-Agent': 'Kado'}
        if settings.SMS_AUTHORIZATION:
            headers['Authorization'] = settings.SMS_AUTHORIZATION
        request = urllib.request.Request(settings.SMS_URL, (urlencode(body) if form else json.dumps(body)).encode(), {**headers, **json.loads(settings.SMS_HEADERS)})
        try:
            with _opener.open(request, timeout=5):  # le site abandonne au bout de 8 secondes
                return
        except urllib.error.HTTPError as error:
            reason = f'réponse {error.code}'
        except OSError:
            reason = 'fournisseur injoignable'
        # Ni le numéro, ni le code, ni la clé dans les journaux.
        raise RuntimeError(f'SMS non envoyé : {reason}')


class NotConfigured:
    def send(self, phone, text):
        raise RuntimeError('SMS_BACKEND n’est pas configuré : choisir un fournisseur avant la mise en service')
