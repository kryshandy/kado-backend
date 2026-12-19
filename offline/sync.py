from django.utils import timezone

from common.errors import KadoError
from ledger.credit import credit_ticket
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
            client = read_client_code(item['client'], ticket.occurred_at)
            credit = credit_ticket(ticket.id, client)
            results.append({'status': 'CREDITED', 'replayed': credit['replayed'], 'programs': credit['programs'],
                            'client': client_label(client, merchant_id)})
        except KadoError as error:
            results.append({'status': 'REJECTED', 'code': error.code, 'message': error.message})
    Device.objects.filter(pk__in=devices).update(last_sync_at=timezone.now())
    return results
