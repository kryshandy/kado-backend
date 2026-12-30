from django.db import IntegrityError, transaction
from django.utils import timezone

from common.errors import KadoError
from ledger.credit import credit_ticket
from ledger.models import Ticket
from ledger.tickets import open_ticket
from sharing.services import client_label

from .models import Device
from .sales import read_client_code, register_sale


STATUSES = ('CREDITED', 'WAITING_CLIENT', 'REJECTED')


def sync_sales(merchant_id, sales):
    """La caisse vide sa file d'attente.

    Chaque vente est traitée à part : une vente refusée ne bloque pas les suivantes. Seuls les
    refus définitifs sont rendus ; une panne du serveur laisse tout dans la file de la caisse.
    """
    results, devices = [], set()
    for item in sales:
        try:
            ticket = register_sale(item['sale'], merchant_id)
            devices.add(ticket.device_id)
            if not item.get('client'):
                results.append({'status': 'CREDITED' if ticket.used_at else 'WAITING_CLIENT'})
                continue
            results.append(_credit(ticket, *read_client_code(item['client'], ticket.occurred_at)))
        except KadoError as error:
            results.append({'status': 'REJECTED', 'code': error.code, 'message': error.message})
    Device.objects.filter(pk__in=devices).update(last_sync_at=timezone.now())
    return results


def _credit(ticket, client, client_code):
    credit = credit_ticket(ticket.id, client, client_code)
    return {'status': 'CREDITED', 'replayed': credit['replayed'], 'programs': credit['programs'], 'client': client_label(client, ticket.merchant_id)}


@transaction.atomic
def credit_client(staff, sale_id, amount, client_code):
    """La caisse scanne le client avec du réseau : aucun appareil à autoriser, le compte du caissier suffit.

    La caisse choisit l'identifiant de la vente : si la réponse se perd, elle renvoie le même et rien n'est compté deux fois.
    """
    client, mark = read_client_code(client_code, timezone.now())
    ticket = Ticket.objects.filter(pk=sale_id).first()
    if ticket is None:
        try:
            with transaction.atomic():
                ticket = open_ticket(staff, amount, id=sale_id)
        except IntegrityError:  # la même vente, envoyée deux fois au même instant
            ticket = Ticket.objects.get(pk=sale_id)
    if (ticket.staff_id, ticket.amount) != (staff.id, amount):
        raise KadoError('FORBIDDEN')
    return _credit(ticket, client, mark)
