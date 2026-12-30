"""Comptes d'essai de la version en ligne. Rien ici ne marche sans COMPTES_ESSAI=true."""
from django.conf import settings
from django.utils.crypto import salted_hmac

PHONES = '+237600000'  # +237600000000 à +237600000999 : aucun opérateur n'attribue ces numéros
TEAM_DOMAIN = '@essai.kado.test'  # .test n'existe pas sur Internet


def is_trial(target):
    return target.startswith(PHONES) or target.endswith(TEAM_DOMAIN)


def trial_code(target):
    """Le code fixe d'un compte d'essai, sinon None.

    Il vient du secret du serveur, car ce dépôt est public. L'équipe a le sien : deviner celui des clients n'ouvre pas l'administration.
    """
    if not settings.COMPTES_ESSAI or not is_trial(target):
        return None
    group = 'equipe' if target.endswith(TEAM_DOMAIN) else 'numeros'
    return f'{int(salted_hmac("kado.essai", group, algorithm="sha256").hexdigest(), 16) % 1_000_000:06d}'
