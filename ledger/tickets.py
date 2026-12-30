from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from common.days import local_day
from common.errors import KadoError
from common.tokens import read_server_token, seal_server_token
from merchants.models import Merchant, Staff

from .models import LedgerEntry, Ticket


def check_staff_limits(staff, amount, moment):
    if amount > staff.max_amount:
        raise KadoError('AMOUNT_TOO_HIGH')
    start, end = local_day(moment)
    given = LedgerEntry.objects.filter(
        transaction__staff=staff, transaction__occurred_at__gte=start, transaction__occurred_at__lt=end,
        version__definition__counter__type='POINTS',
    ).aggregate(total=Sum('gained'))['total'] or 0
    if given >= staff.daily_points_cap:
        raise KadoError('STAFF_CAP_REACHED')


def open_ticket(staff, amount, **chosen):
    if staff.merchant.status != Merchant.Status.ACTIVE:
        raise KadoError('MERCHANT_UNAVAILABLE')
    now = timezone.now()
    if staff.role != Staff.Role.OWNER:  # ces limites protègent le propriétaire : seul à sa caisse, personne ne pourrait le débloquer
        check_staff_limits(staff, amount, now)
    return Ticket.objects.create(
        merchant=staff.merchant, store_id=staff.store_id, staff=staff, amount=amount,
        occurred_at=now, received_at=now, expires_at=now + settings.TICKET_LIFETIME, **chosen,
    )


def create_ticket(staff, amount):
    ticket = open_ticket(staff, amount)
    token = seal_server_token('T', {'id': str(ticket.id)})
    # Après « # », le jeton n'est jamais envoyé au serveur web : il n'apparaît dans aucun journal.
    return {'ticketId': ticket.id, 'token': token, 'qrUrl': f'{settings.PUBLIC_URL}/q#{token}',
            'amount': amount, 'expiresAt': ticket.expires_at}


@transaction.atomic
def cancel_ticket(merchant_id, ticket_id):
    """Montant tapé de travers : le code affiché ne donne plus rien. Trop tard si le client l'a déjà scanné."""
    ticket = Ticket.objects.select_for_update().filter(pk=ticket_id, merchant_id=merchant_id).first()
    if ticket is None:
        raise KadoError('NOT_FOUND')
    if ticket.used_at:
        raise KadoError('TICKET_USED')
    ticket.expires_at = min(ticket.expires_at, timezone.now())
    ticket.save(update_fields=['expires_at'])


def ticket_id_from(token):
    return read_server_token(token, 'T')['id']
