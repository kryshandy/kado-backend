from django.db import transaction
from django.utils import timezone

from backoffice.models import AuditLog
from common.errors import KadoError

from .models import Counter, LedgerEntry, Reward, Transaction


@transaction.atomic
def reverse(tx_id, actor, reason, merchant_id=None):
    """Annule un achat par une écriture inverse. L'achat d'origine reste visible, tel quel."""
    purchases = Transaction.objects.select_related('card').filter(kind=Transaction.Kind.GAIN)
    tx = purchases.filter(card__merchant_id=merchant_id).filter(pk=tx_id).first() if merchant_id else purchases.filter(pk=tx_id).first()
    if tx is None:
        raise KadoError('NOT_FOUND')
    entries = list(tx.entries.select_related('version').order_by('version__program_id'))
    # Même ordre de verrous que pour un crédit : les compteurs d'abord.
    counters = {c.program_id: c for c in Counter.objects.select_for_update().filter(card=tx.card).order_by('program_id')}
    rewards = list(Reward.objects.select_for_update().filter(transaction=tx))
    if Transaction.objects.filter(reverses=tx).exists():
        raise KadoError('ALREADY_REVERSED')
    now = timezone.now()
    # Une réservation dépassée ne compte plus : le cadeau n'a jamais été remis.
    if any(r.status == Reward.Status.USED or (r.status == Reward.Status.RESERVED and r.reserved_until > now) for r in rewards):
        raise KadoError('REWARD_ALREADY_USED')

    inverse = Transaction.objects.create(card=tx.card, staff=None, kind=Transaction.Kind.REVERSAL, amount=tx.amount,
                                         occurred_at=now, created_at=now, reverses=tx, reason=reason)
    for entry in entries:
        counter = counters[entry.version.program_id]
        before = counter.value
        # On retire l'effet réel sur le compteur, y compris quand l'achat l'avait remis à zéro.
        counter.value = max(0, before - (entry.counter_after - entry.counter_before))
        counter.save(update_fields=['value'])
        LedgerEntry.objects.create(transaction=inverse, version=entry.version, gained=-entry.gained, counter_before=before, counter_after=counter.value)
    Reward.objects.filter(transaction=tx).update(status=Reward.Status.CANCELLED)
    AuditLog.objects.create(actor_id=actor.id, merchant_id=tx.card.merchant_id, action='PURCHASE_REVERSED', object_id=str(tx.id), details={'reason': reason})
    return inverse
