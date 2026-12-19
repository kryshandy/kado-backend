from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Max, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from accounts.models import User
from backoffice.models import AuditLog
from common.days import local_day
from common.errors import KadoError
from ledger.models import Card, Reward, Transaction

from sharing.services import VISIT

from .models import Merchant, Staff, Store

R = Staff.Role
MAX_STAFF = {Merchant.Plan.FREE: 2, Merchant.Plan.PRO: 6}  # propriétaire compris ; sans limite en Business
MANAGED_BY = {R.OWNER: set(R), R.MANAGER: {R.CASHIER, R.SUPERVISOR}}


@transaction.atomic
def create_merchant(user, name, sector, address, color):
    if user.jobs.filter(role=R.OWNER, merchant__status=Merchant.Status.PENDING).exists():
        raise KadoError('ALREADY_EXISTS')  # un seul dossier en attente par personne
    merchant = Merchant.objects.create(name=name, sector=sector, color=color)
    store = Store.objects.create(merchant=merchant, name='Principal', address=address)
    Staff.objects.create(user=user, merchant=merchant, store=store, role=R.OWNER, code='1001')
    return merchant


def _check_team_size(merchant):
    limit = MAX_STAFF.get(merchant.plan)
    if limit and merchant.staff.filter(is_active=True).count() >= limit:
        raise KadoError('PLAN_LIMIT')


def _next_code(merchant):
    codes = [int(c) for c in merchant.staff.values_list('code', flat=True) if c.isdigit()]
    return str(max(codes, default=1000) + 1)


@transaction.atomic
def add_staff(boss, phone, first_name, role, store=None):
    if role not in MANAGED_BY[boss.role]:
        raise KadoError('FORBIDDEN')
    Merchant.objects.select_for_update().get(pk=boss.merchant_id)  # deux ajouts simultanés auraient le même matricule
    user, _ = User.objects.get_or_create(phone=phone, defaults={'first_name': first_name})
    if Staff.objects.filter(user=user, merchant_id=boss.merchant_id).exists():
        raise KadoError('ALREADY_EXISTS')
    _check_team_size(boss.merchant)
    staff = Staff.objects.create(user=user, merchant_id=boss.merchant_id, store=store or boss.store, role=role, code=_next_code(boss.merchant))
    _log(boss, 'STAFF_ADDED', staff.id, {'role': role})
    return staff


@transaction.atomic
def update_staff(boss, staff_id, changes):
    staff = Staff.objects.select_for_update().filter(pk=staff_id, merchant_id=boss.merchant_id).first()
    if staff is None:
        raise KadoError('NOT_FOUND')
    allowed = MANAGED_BY[boss.role]
    # Personne ne modifie son propre accès : un commerce ne peut pas se retrouver sans propriétaire.
    if staff.pk == boss.pk or staff.role not in allowed or changes.get('role', staff.role) not in allowed:
        raise KadoError('FORBIDDEN')
    if changes.get('is_active') and not staff.is_active:
        _check_team_size(boss.merchant)
    for field, value in changes.items():
        setattr(staff, field, value)
    staff.save(update_fields=list(changes))
    _log(boss, 'STAFF_UPDATED', staff.id, changes)
    return staff


def _log(boss, action, object_id, details):
    AuditLog.objects.create(actor_id=boss.user_id, merchant_id=boss.merchant_id, action=action, object_id=str(object_id), details=details)


def statistics(merchant):
    now = timezone.now()
    today, _ = local_day(now)
    month = today - timedelta(days=29)
    purchases = Transaction.objects.filter(card__merchant=merchant, kind=Transaction.Kind.GAIN, reversal=None)
    recent = purchases.filter(occurred_at__gte=month)
    cards = Card.objects.filter(merchant=merchant).annotate(
        visits=Count('transactions', filter=VISIT), last=Max('transactions__occurred_at', filter=VISIT))
    active = cards.filter(last__gte=month)
    days = dict(recent.annotate(day=TruncDate('occurred_at')).values_list('day').annotate(n=Count('id')))
    first = timezone.localtime(month).date()
    return {
        'clients': cards.count(),
        'activeClients': active.count(),
        'returningClients': active.filter(visits__gt=1).count(),
        'absentClients': cards.filter(last__lt=month).count(),
        'purchases': recent.count(),
        'revenue': recent.aggregate(total=Sum('amount'))['total'] or 0,
        'rewardsUnlocked': Reward.objects.filter(card__merchant=merchant).exclude(status='CANCELLED').count(),
        'rewardsUsed': Reward.objects.filter(card__merchant=merchant, status='USED').count(),
        'perDay': [{'day': first + timedelta(days=i), 'purchases': days.get(first + timedelta(days=i), 0)} for i in range(30)],
    }
