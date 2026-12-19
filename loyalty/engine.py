from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from common.days import local_day
from common.errors import KadoError
from ledger.models import Counter, LedgerEntry, Reward

from .models import Program, ProgramVersion
from .rules import advance, increment, is_eligible


def version_in_force(program, moment):
    """La règle affichée au moment de l'achat, même si la vente n'arrive que le lendemain."""
    return program.versions.filter(published_at__lte=moment).order_by('-number').first()


def _credits_that_day(card, program, moment):
    start, end = local_day(moment)
    return LedgerEntry.objects.filter(
        transaction__card=card, version__program=program, gained__gt=0, transaction__reversal=None,
        transaction__occurred_at__gte=start, transaction__occurred_at__lt=end,
    ).count()


def apply_programs(tx, store_id, now):
    """Applique tous les programmes actifs à un achat, dans la transaction en cours.

    Les programmes sont indépendants : celui qui a atteint sa limite du jour est ignoré, et
    l'achat n'est refusé que si AUCUN programme n'avance pour cette raison.
    """
    card, local = tx.card, timezone.localtime(tx.occurred_at)
    advanced = limited = False

    # Ordre stable : les verrous sont toujours pris dans le même sens, donc sans blocage croisé.
    for program in Program.objects.filter(merchant_id=card.merchant_id, status=Program.Status.ACTIVE).order_by('id'):
        version = version_in_force(program, tx.occurred_at)
        if version is None:
            continue
        rule = version.definition
        if not is_eligible(rule, tx.amount, str(store_id), local.isoweekday(), local.strftime('%H:%M')):
            continue

        counter, _ = Counter.objects.get_or_create(card=card, program=program)
        counter = Counter.objects.select_for_update().get(pk=counter.pk)
        limit = rule['limits']['maxCreditsPerClientPerDay']
        if limit and _credits_that_day(card, program, tx.occurred_at) >= limit:
            limited = True
            continue
        gained = increment(rule, tx.amount)
        if not gained:
            continue

        before = counter.value
        counter.value, unlocked = advance(rule, before, gained)
        counter.save(update_fields=['value'])
        LedgerEntry.objects.create(transaction=tx, version=version, gained=gained, counter_before=before, counter_after=counter.value)
        Reward.objects.bulk_create([
            Reward(card=card, transaction=tx, details=reward, expires_at=now + timedelta(days=reward['validDays']))
            for reward in (rule['tiers'][i]['reward'] for i in unlocked)
        ])
        advanced = True

    if limited and not advanced:
        raise KadoError('LIMIT_REACHED')


def publish(program, definition, text, user):
    last = program.versions.order_by('-number').first()
    version = ProgramVersion.objects.create(
        program=program, number=last.number + 1 if last else 1, definition=definition,
        display_text=text, published_by=user, published_at=timezone.now(),
    )
    program.status = Program.Status.ACTIVE
    program.save(update_fields=['status'])
    return version
