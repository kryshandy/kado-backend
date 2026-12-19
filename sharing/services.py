from django.db import transaction
from django.db.models import Count, F, Max, Q

from common.errors import KadoError
from ledger.models import Card

from .models import Consent, ConsentEvent, Scope

VISIT = Q(transactions__kind='GAIN', transactions__reversal=None)


def visible_profile(user, client_number, scopes):
    """Le SEUL endroit qui décide de ce qu'un commerçant voit d'un client."""
    names = [user.first_name if Scope.FIRST_NAME in scopes else '', user.last_name if Scope.LAST_NAME in scopes else '']
    return {
        'label': ' '.join(filter(None, names)) or f'Client n° {client_number}',
        'phone': user.phone if Scope.PHONE in scopes else None,
        # Jour et mois seulement : souhaiter un anniversaire ne demande pas de connaître l'âge.
        'birthday': user.birth_date.strftime('%d/%m') if Scope.BIRTHDAY in scopes and user.birth_date else None,
        'sex': user.sex or None if Scope.SEX in scopes else None,
    }


def _granted(client, merchant_id):
    return set(Consent.objects.filter(client=client, merchant_id=merchant_id, granted=True).values_list('scope', flat=True))


def get_sharing(client, merchant_id):
    card = Card.objects.filter(client=client, merchant_id=merchant_id).first()
    if card is None:
        raise KadoError('NOT_FOUND')
    scopes = _granted(client, merchant_id)
    return {
        'scopes': {s.value: s in scopes for s in Scope},
        # Exactement ce que la boutique voit : le client n'a pas à nous croire sur parole.
        'seenByShop': visible_profile(client, card.client_number, scopes),
    }


@transaction.atomic
def update_sharing(client, merchant_id, changes):
    get_sharing(client, merchant_id)  # refuse si le client n'a pas de carte ici
    for scope, granted in changes.items():
        Consent.objects.update_or_create(client=client, merchant_id=merchant_id, scope=scope, defaults={'granted': granted})
        ConsentEvent.objects.create(client_id=client.id, merchant_id=merchant_id, scope=scope, granted=granted)
    return get_sharing(client, merchant_id)


@transaction.atomic
def allow_all_notifications(client, granted):
    """Un seul geste pour toutes ses boutiques. Seuls les vrais changements entrent dans l'historique."""
    for merchant_id in Card.objects.filter(client=client).values_list('merchant_id', flat=True):
        if (Scope.NOTIFICATIONS in _granted(client, merchant_id)) != granted:
            update_sharing(client, merchant_id, {Scope.NOTIFICATIONS.value: granted})


def client_label(client, merchant_id):
    return get_sharing(client, merchant_id)['seenByShop']['label']


def shop_clients(merchant_id):
    return (Card.objects.filter(merchant_id=merchant_id).select_related('client')
            .annotate(visits=Count('transactions', filter=VISIT), last_visit=Max('transactions__occurred_at', filter=VISIT)).order_by(F('last_visit').desc(nulls_last=True), 'created_at'))


def describe_clients(cards, merchant_id):
    granted = {}
    for client_id, scope in Consent.objects.filter(merchant_id=merchant_id, granted=True, client__in=[c.client_id for c in cards]).values_list('client_id', 'scope'):
        granted.setdefault(client_id, set()).add(scope)
    return [{'clientNumber': c.client_number, **visible_profile(c.client, c.client_number, granted.get(c.client_id, set())),
             'visits': c.visits, 'lastVisit': c.last_visit} for c in cards]
