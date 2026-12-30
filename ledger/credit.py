import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from backoffice.models import Alert, AuditLog
from common.errors import KadoError
from common.tokens import token_kind
from loyalty.engine import apply_programs
from loyalty.rules import next_tier
from merchants.models import Merchant, Staff

from .models import Card, Ticket, Transaction
from .tickets import ticket_id_from

WATCH_WINDOW = timedelta(days=3)
WATCH_COUNT = 6


def get_or_create_card(client, merchant_id):
    card, created = Card.objects.get_or_create(
        client=client, merchant_id=merchant_id,
        # Aléatoire : le numéro ne dit rien de l'ordre d'arrivée du client.
        defaults={'client_number': 1000 + secrets.randbelow(999_000)},
    )
    return card, created


def _watch_cashier(tx, now):
    """Ne bloque rien : un bon client revient souvent. Une personne de Kado regarde et tranche."""
    if tx.staff_id is None:
        return
    # Date de l'achat, pas de l'envoi : une caisse hors ligne envoie plusieurs jours d'un coup.
    count = Transaction.objects.filter(card_id=tx.card_id, staff_id=tx.staff_id, kind=Transaction.Kind.GAIN,
                                       occurred_at__gt=tx.occurred_at - WATCH_WINDOW, occurred_at__lte=tx.occurred_at).count()
    if count < WATCH_COUNT:
        return
    who = {'matricule': tx.staff.code, 'clientNumber': tx.card.client_number}
    known = Alert.objects.filter(merchant_id=tx.card.merchant_id, kind=Alert.Kind.SAME_CASHIER, details__contains=who, created_at__gt=now - WATCH_WINDOW)
    if not known.exists():
        Alert.objects.create(merchant_id=tx.card.merchant_id, kind=Alert.Kind.SAME_CASHIER, details={**who, 'achats': count, 'jours': WATCH_WINDOW.days})


@transaction.atomic
def credit_ticket(ticket_id, client, client_code=None):
    """Donne un ticket à un client. Tout passe, ou rien.

    Le verrou sur le ticket fait attendre les scans simultanés : un seul gagne, les autres
    voient ensuite qu'il est utilisé. Si la suite échoue, le ticket redevient libre.
    `client_code` : empreinte du code montré par le client, qui ne sert qu'à un achat.
    """
    if not client.is_active:
        raise KadoError('FORBIDDEN')
    ticket = Ticket.objects.select_for_update().filter(pk=ticket_id).first()
    now = timezone.now()  # lue après l'attente du verrou : une annulation passée entre-temps compte
    if ticket is None:
        raise KadoError('INVALID_TOKEN')
    if ticket.used_at:
        if ticket.used_by_id != client.id:
            raise KadoError('TICKET_USED')
        # Réseau coupé puis nouvel envoi : on rend le premier résultat, sans recréditer.
        return describe(ticket.transaction, replayed=True)
    if ticket.expires_at <= now:
        raise KadoError('TICKET_EXPIRED')
    if not Merchant.objects.filter(pk=ticket.merchant_id, status=Merchant.Status.ACTIVE).exists():
        raise KadoError('MERCHANT_UNAVAILABLE')
    if Staff.objects.filter(user=client, merchant_id=ticket.merchant_id, is_active=True).exists():
        raise KadoError('SELF_CREDIT_BLOCKED')

    ticket.used_at, ticket.used_by, ticket.client_code = now, client, client_code
    try:
        with transaction.atomic():
            ticket.save(update_fields=['used_at', 'used_by', 'client_code'])
    except IntegrityError as exc:
        raise KadoError('CLIENT_CODE_USED') from exc
    card, new_card = get_or_create_card(client, ticket.merchant_id)
    tx = Transaction.objects.create(
        card=card, ticket=ticket, staff_id=ticket.staff_id, kind=Transaction.Kind.GAIN,
        amount=ticket.amount, occurred_at=ticket.occurred_at, created_at=now,
    )
    apply_programs(tx, ticket.store_id, now)
    _watch_cashier(tx, now)
    AuditLog.objects.create(actor_id=client.id, merchant_id=ticket.merchant_id, action='TICKET_CREDITED', object_id=str(tx.id))
    return describe(tx, replayed=False, new_card=new_card)


def credit_from_token(token, client):
    """Le client scanne un ticket : affiché par le caissier, ou imprimé par une caisse sans réseau."""
    from offline.sales import register_sale

    ticket_id = register_sale(token).id if token_kind(token) == 'O' else ticket_id_from(token)
    return credit_ticket(ticket_id, client)


def describe(tx, replayed, new_card=False):
    programs = []
    for entry in tx.entries.select_related('version').order_by('id'):
        rule = entry.version.definition
        tier = next_tier(rule, entry.counter_after)
        programs.append({
            'name': rule['name'], 'unit': rule['counter']['type'], 'gained': entry.gained, 'after': entry.counter_after,
            'text': entry.version.display_text,
            # Le cycle vient de se terminer : le dernier palier atteint, pour montrer la carte pleine avant qu'elle reparte de zéro.
            'completed': rule['tiers'][-1]['threshold'] if entry.gained > 0 and entry.counter_after == 0 else None,
            'next': tier and tier['threshold'], 'nextReward': tier and tier['reward']['label'],
        })
    merchant = tx.card.merchant
    return {
        'transactionId': tx.id, 'replayed': replayed, 'newCard': new_card, 'amount': tx.amount, 'occurredAt': tx.occurred_at,
        'merchant': {'id': merchant.id, 'name': merchant.name, 'sector': merchant.sector, 'color': merchant.color},
        'programs': programs,
        'unlocked': [{'id': r.id, 'label': r.details['label'], 'expiresAt': r.expires_at} for r in tx.rewards.all()],
    }
