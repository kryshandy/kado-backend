"""Ventes faites sans réseau, signées par la caisse."""
import hashlib
from datetime import datetime, timedelta, timezone as tz

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from backoffice.models import Alert, AuditLog
from common.errors import KadoError
from common.tokens import read_device_token
from ledger.models import Ticket
from ledger.tickets import check_staff_limits
from merchants.models import Staff

from .models import Device

CLOCK_TOLERANCE = timedelta(minutes=5)
CLIENT_CODE_LIFETIME = timedelta(minutes=2)


class SalePayload(serializers.Serializer):
    """Noms courts : chaque caractère compte pour que le QR reste lisible sur un ticket imprimé."""

    n = serializers.IntegerField(min_value=1, max_value=2**53 - 1)  # numéro de vente de cette caisse, toujours croissant
    a = serializers.IntegerField(min_value=1, max_value=10_000_000)  # montant en FCFA
    t = serializers.IntegerField(min_value=1, max_value=32_503_680_000)  # moment de la vente, en secondes Unix
    s = serializers.CharField(max_length=8, required=False)  # matricule du caissier
    r = serializers.CharField(max_length=32, required=False)  # numéro du ticket de caisse


def _find(kind):
    return lambda device_id: Device.objects.filter(pk=device_id, kind=kind).first()


def register_sale(token, merchant_id=None):
    """Enregistre la vente et renvoie son ticket.

    Peut être appelée plusieurs fois, par la caisse et par le client : une seule ligne est créée.
    """
    payload, device = read_device_token(token, 'O', _find(Device.Kind.TERMINAL))
    data = SalePayload(data=payload)
    if not data.is_valid():
        raise KadoError('INVALID_TOKEN')
    sale = data.validated_data
    if merchant_id and device.merchant_id != merchant_id:
        raise KadoError('FORBIDDEN')

    sold_at = datetime.fromtimestamp(sale['t'], tz.utc)
    ticket = Ticket.objects.filter(device=device, sequence=sale['n']).first()
    if ticket is None:
        now = timezone.now()
        if sold_at > now + CLOCK_TOLERANCE:
            raise KadoError('DEVICE_CLOCK')
        if sold_at + settings.OFFLINE_WINDOW <= now:
            raise KadoError('OFFLINE_TOO_OLD')
        ticket, _ = Ticket.objects.get_or_create(
            device=device, sequence=sale['n'],
            defaults={
                'merchant_id': device.merchant_id, 'store_id': device.store_id, 'staff': _seller(device, sale, sold_at),
                'receipt_number': sale.get('r', ''), 'amount': sale['a'],
                'occurred_at': sold_at, 'received_at': now, 'expires_at': sold_at + settings.OFFLINE_WINDOW,
            },
        )
    # Même numéro, autre contenu : la caisse a été copiée ou restaurée. On ne devine pas, on alerte.
    if (ticket.amount, ticket.occurred_at) != (sale['a'], sold_at):
        Alert.objects.create(merchant_id=device.merchant_id, kind=Alert.Kind.DEVICE_CONFLICT,
                             details={'device': device.id, 'sequence': sale['n'], 'received': sale['a'], 'known': ticket.amount})
        raise KadoError('DEVICE_CONFLICT')
    return ticket


def _seller(device, sale, sold_at):
    if 's' not in sale:
        if sale['a'] > device.max_amount:
            raise KadoError('AMOUNT_TOO_HIGH')
        return None
    staff = Staff.objects.filter(merchant_id=device.merchant_id, code=sale['s']).first()
    if staff is None:
        raise KadoError('INVALID_TOKEN')
    if not staff.is_active:
        # Ses ventes d'avant son départ comptent encore. Après, son appareil signe toujours, mais ne vaut plus rien.
        left = AuditLog.objects.filter(action='STAFF_UPDATED', object_id=str(staff.id), details__is_active=False).order_by('-id').first()
        if left is None or sold_at >= left.created_at:
            raise KadoError('FORBIDDEN')
    try:
        check_staff_limits(staff, sale['a'], sold_at)
    except KadoError as over:
        if staff.role != Staff.Role.OWNER:
            raise
        # Le client est déjà parti : on garde la vente. Mais le matricule vient de l'appareil, pas d'une connexion, donc l'équipe Kado regarde.
        Alert.objects.create(merchant_id=device.merchant_id, kind=Alert.Kind.OWNER_OFFLINE,
                             details={'device': device.id, 'sequence': sale['n'], 'montant': sale['a'], 'limite': over.code})
    return staff


def read_client_code(token, sold_at):
    """Code affiché par le téléphone du client, signé sur place : il marche sans réseau.

    Il doit avoir été produit au moment de la vente, pas après. Rend aussi son empreinte, sans la signature : elle peut s'écrire de deux façons.
    """
    payload, device = read_device_token(token, 'C', _find(Device.Kind.PHONE))
    shown_at = payload.get('t')
    if not isinstance(shown_at, int) or abs(shown_at - sold_at.timestamp()) > CLIENT_CODE_LIFETIME.total_seconds():
        raise KadoError('CLIENT_CODE_STALE')
    return device.owner, hashlib.sha256(token.rpartition('.')[0].encode()).hexdigest()
