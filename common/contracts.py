"""Ce que le web et le mobile ont le droit d'attendre du serveur.

Tout est lu dans le code : routes, codes d'erreur et listes de valeurs. Le résultat est
contrats/api.json, copié dans les trois projets par « manage.py contrats ».
"""
import json
import re

from django.conf import settings

from accounts.models import User
from activity.models import Event
from backoffice.models import Alert
from config import VERSION, urls
from ledger.models import Reward, Transaction
from loyalty.definition import CounterSerializer, DefinitionSerializer, RewardSerializer
from loyalty.models import Program
from merchants.models import Merchant, Staff
from merchants.views import MerchantSerializer
from offline.models import Device
from offline.sync import STATUSES
from partner.urls import urlpatterns as partner
from reminders.models import ReminderSettings
from sharing.models import Scope

from .errors import MESSAGES

FOLDER = settings.BASE_DIR / 'contrats'


def _routes(patterns):
    """« me/shops/<uuid:merchant_id>/sharing » devient « /me/shops/{}/sharing »."""
    return {
        '/' + re.sub(r'<[^>]+>', '{}', str(p.pattern)): sorted(m.upper() for m in ('get', 'post', 'put', 'patch', 'delete') if hasattr(p.callback.view_class, m))
        for p in patterns
    }


def _choices(field):
    return list(field.choices)


def build():
    return {
        'version': VERSION,
        'routes': _routes(urls.api),
        'partenaire': _routes(partner),
        'erreurs': sorted([*MESSAGES, 'INTERNAL']),
        'listes': {
            'commerce': Merchant.Status.values,
            'offre': Merchant.Plan.values,
            'activite': _choices(MerchantSerializer().fields['sector']),
            'employe': Staff.Role.values,
            'administration': User.AdminRole.values,
            'partage': Scope.values,
            'frequence': ReminderSettings.Frequency.values,
            'evenement': Event.Kind.values,
            'source': Event.Source.values,
            'regle': Program.Status.values,
            'compteur': _choices(CounterSerializer().fields['type']),
            'recompense': _choices(RewardSerializer().fields['type']),
            'cycle': _choices(DefinitionSerializer().fields['cycle']),
            'cadeau': Reward.Status.values,
            'operation': Transaction.Kind.values,
            'appareil': Device.Kind.values,
            'alerte': Alert.Kind.values,
            'venteEnvoyee': list(STATUSES),
        },
    }


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + '\n'


def read(name):
    return json.loads((FOLDER / name).read_text('utf-8'))


def shape(value):
    """La forme d'une réponse, sans ses valeurs : c'est elle que les écrans connaissent."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    return 'vide' if value is None else type(value).__name__
