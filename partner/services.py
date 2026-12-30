"""Ventes venues d'un logiciel de caisse ou d'un ERP.

Kado ne facture rien et ne bloque jamais la caisse : il reçoit un montant, une heure et un
numéro de ticket, puis répond avec de quoi récompenser le client.
"""
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import User
from backoffice.models import AuditLog
from common.errors import KadoError
from common.tokens import seal_server_token
from ledger.credit import credit_ticket, describe
from ledger.models import Card, Reward, Ticket
from ledger.reversal import reverse
from merchants.models import Merchant
from offline.sales import CLOCK_TOLERANCE, read_client_code
from sharing.services import client_label

from .models import ApiKey, ReceiptClaim, Refund, Sale, digest

MAX_CLAIMS_PER_DAY = 10
MAX_CORRECTIONS = 3


def create_key(actor, store, label):
    secret = ApiKey.generate()
    key = ApiKey.objects.create(merchant_id=store.merchant_id, store=store, label=label, prefix=secret[:12], digest=digest(secret), created_by=actor.id)
    AuditLog.objects.create(actor_id=actor.id, merchant_id=store.merchant_id, action='API_KEY_CREATED', object_id=str(key.id), details={'label': label})
    return key, secret


def revoke_key(actor, key_id, reason, **owner):
    if not ApiKey.objects.filter(pk=key_id, revoked_at=None, **owner).update(revoked_at=timezone.now()):
        raise KadoError('NOT_FOUND')
    AuditLog.objects.create(actor_id=actor.id, merchant_id=owner.get('merchant_id'), action='API_KEY_REVOKED', object_id=str(key_id), details={'reason': reason})


def describe_sale(sale):
    ticket = sale.ticket
    remaining = sale.amount - sale.refunded
    answer = {'reference': sale.reference, 'amount': sale.amount, 'refunded': sale.refunded, 'occurredAt': sale.occurred_at, 'qr': None, 'printText': None, 'client': None}
    if not remaining:
        return {**answer, 'status': 'REFUNDED'}
    if ticket.used_at:
        credit = describe(ticket.transaction, replayed=False)
        return {**answer, 'status': 'CREDITED', 'client': client_label(ticket.used_by, sale.merchant_id), 'programs': credit['programs'], 'unlocked': credit['unlocked']}
    if ticket.expires_at <= timezone.now():
        return {**answer, 'status': 'EXPIRED'}
    token = seal_server_token('T', {'id': str(ticket.id)})
    last_day = timezone.localtime(ticket.expires_at).strftime('%d/%m à %H:%M')
    return {**answer, 'status': 'WAITING_CLIENT', 'qr': f'{settings.PUBLIC_URL}/q#{token}', 'printText': f'Scannez pour gagner vos points Kado, avant le {last_day}.'}


def record_sale(store, max_amount, reference, amount, occurred_at=None, client_code=None):
    """Idempotent : le même numéro de ticket rend toujours la même vente."""
    now = timezone.now()
    occurred_at = occurred_at or now
    known = {'store': store, 'reference': reference}
    sale = Sale.objects.filter(**known).first()
    if sale is None:
        if not Merchant.objects.filter(pk=store.merchant_id, status=Merchant.Status.ACTIVE).exists():
            raise KadoError('MERCHANT_UNAVAILABLE')
        if amount > max_amount:
            raise KadoError('AMOUNT_TOO_HIGH')
        if occurred_at > now + CLOCK_TOLERANCE:
            raise KadoError('DEVICE_CLOCK')
        if occurred_at + settings.OFFLINE_WINDOW <= now:
            raise KadoError('OFFLINE_TOO_OLD')
        try:
            with transaction.atomic():
                sale = Sale.objects.create(**known, merchant_id=store.merchant_id, amount=amount, occurred_at=occurred_at,
                                           ticket=_ticket(store, reference, amount, occurred_at, now))
        except IntegrityError:  # la même vente est arrivée deux fois en même temps
            sale = Sale.objects.get(**known)
    if sale.amount != amount:
        raise KadoError('REFERENCE_CONFLICT')

    refusal = None
    if not sale.ticket.used_at and not sale.refunded:
        try:
            if client_code:
                credit_ticket(sale.ticket_id, *read_client_code(client_code, occurred_at))
            else:
                _credit_waiting_claim(sale)
        except KadoError as error:
            # La vente reste enregistrée : le client peut encore scanner son ticket.
            refusal = {'code': error.code, 'message': error.message}
        sale.ticket.refresh_from_db()
    return {**describe_sale(sale), 'creditRefused': refusal}


def _ticket(store, reference, amount, occurred_at, now):
    return Ticket.objects.create(merchant_id=store.merchant_id, store=store, receipt_number=reference[-32:], amount=amount,
                                 occurred_at=occurred_at, received_at=now, expires_at=occurred_at + settings.OFFLINE_WINDOW)


def import_sales(store, max_amount, rows):
    """Fichier du soir : chaque ligne est traitée à part, une erreur ne bloque pas les autres."""
    results = []
    for row in rows:
        try:
            results.append({'reference': row['reference'], 'status': record_sale(store, max_amount, **row)['status']})
        except KadoError as error:
            results.append({'reference': row['reference'], 'status': 'REJECTED', 'code': error.code, 'message': error.message})
    return results


@transaction.atomic
def refund_sale(store, actor, reference, refund_reference, amount=None, reason='Retour en caisse'):
    """Le magasin a déjà rendu l'argent : Kado s'adapte et ne refuse jamais un retour valable."""
    sale = Sale.objects.select_for_update().filter(store=store, reference=reference).first()
    if sale is None:
        raise KadoError('NOT_FOUND')
    remaining = sale.amount - sale.refunded
    known = Refund.objects.filter(sale=sale, reference=refund_reference).first()
    if known:
        if amount and amount != known.amount:
            raise KadoError('REFERENCE_CONFLICT')
        return {**describe_sale(sale), 'points': 'ALREADY_DONE'}
    amount = amount or remaining
    if not remaining or amount > remaining:
        raise KadoError('REFUND_TOO_HIGH')
    Refund.objects.create(sale=sale, reference=refund_reference, amount=amount)
    sale.refunded += amount
    remaining -= amount

    ticket, points = Ticket.objects.select_for_update().get(pk=sale.ticket_id), 'NONE'
    if not ticket.used_at:
        if remaining:
            ticket.amount = remaining
        else:
            ticket.expires_at = timezone.now()
        ticket.save()
        sale.ticket = ticket
    else:
        client = ticket.used_by
        try:
            reverse(ticket.transaction.id, actor, reason, sale.merchant_id)
            points = 'REMOVED'
            if remaining:
                sale.ticket = _ticket(store, reference, remaining, sale.occurred_at, timezone.now())
                sale.ticket.expires_at = timezone.now() + timedelta(minutes=1)  # crédité tout de suite, même pour une vente ancienne
                sale.ticket.save()
                credit_ticket(sale.ticket_id, client)
                sale.ticket.refresh_from_db()
                points = 'RECALCULATED'
        except KadoError as error:
            if error.code == 'REWARD_ALREADY_USED':
                points = 'KEPT'  # le cadeau gagné avec cet achat est déjà consommé
            elif points == 'NONE':
                raise
    sale.save()
    return {**describe_sale(sale), 'points': points}


def look_up_client(merchant_id, client_code):
    client, _ = read_client_code(client_code, timezone.now())
    card = Card.objects.filter(client=client, merchant_id=merchant_id).first()
    rewards = Reward.objects.filter(card=card, status=Reward.Status.AVAILABLE, expires_at__gt=timezone.now()) if card else []
    return {'client': client_label(client, merchant_id) if card else 'Nouveau client', 'rewards': [{'label': r.details['label'], 'expiresAt': r.expires_at} for r in rewards]}


@transaction.atomic
def claim_receipt(client, store, reference, amount):
    """Pour les logiciels qui ne savent ni appeler une API ni imprimer un QR."""
    User.objects.select_for_update().get(pk=client.pk)  # sinon des envois simultanés dépasseraient la limite
    today = timezone.now() - timedelta(days=1)
    claim = ReceiptClaim.objects.filter(client=client, store=store, reference=reference).first()
    if claim and claim.amount != amount:
        if claim.corrections >= MAX_CORRECTIONS:  # corriger une faute de frappe, pas deviner un montant
            raise KadoError('TOO_MANY_REQUESTS')
        claim.amount, claim.corrections = amount, claim.corrections + 1
        claim.save(update_fields=['amount', 'corrections'])
    elif claim is None:
        if ReceiptClaim.objects.filter(client=client, created_at__gte=today).count() >= MAX_CLAIMS_PER_DAY:
            raise KadoError('TOO_MANY_REQUESTS')
        ReceiptClaim.objects.create(client=client, store=store, reference=reference, amount=amount)
    sale = Sale.objects.filter(store=store, reference=reference, amount=amount, refunded=0).first()
    # Vente inconnue ou montant faux : même réponse, pour ne pas aider à deviner des tickets.
    return {'status': 'CREDITED', 'gain': credit_ticket(sale.ticket_id, client)} if sale else {'status': 'WAITING_SHOP'}


def _credit_waiting_claim(sale):
    claim = ReceiptClaim.objects.filter(store=sale.store, reference=sale.reference, amount=sale.amount,
                                        created_at__gte=timezone.now() - settings.OFFLINE_WINDOW).select_related('client').order_by('created_at').first()
    if claim and claim.client.is_active:
        credit_ticket(sale.ticket_id, claim.client)
