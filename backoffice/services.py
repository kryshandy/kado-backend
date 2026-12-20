from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from accounts.models import User
from common.errors import KadoError
from ledger.models import Reward, Transaction
from merchants.models import Merchant
from offline.models import Device

from .models import Alert, AuditLog

S = Merchant.Status
# Un commerce fermé ou refusé ne revient pas en un clic : il redépose un dossier.
NEXT_STATUS = {S.PENDING: {S.ACTIVE, S.REJECTED}, S.ACTIVE: {S.SUSPENDED, S.CLOSED}, S.SUSPENDED: {S.ACTIVE, S.CLOSED}}


def overview():
    return {
        'activeMerchants': Merchant.objects.filter(status=S.ACTIVE).count(),
        'pendingMerchants': Merchant.objects.filter(status=S.PENDING).count(),
        'clients': User.objects.filter(is_active=True, cards__isnull=False).distinct().count(),
        'transactions': Transaction.objects.filter(kind=Transaction.Kind.GAIN).count(),
        'openAlerts': Alert.objects.filter(resolved_at=None).count(),
    }


@transaction.atomic
def change_merchant_status(actor, merchant_id, status, reason):
    merchant = Merchant.objects.select_for_update().filter(pk=merchant_id).first()
    if merchant is None:
        raise KadoError('NOT_FOUND')
    if status not in NEXT_STATUS.get(merchant.status, set()):
        raise KadoError('INVALID_INPUT')
    AuditLog.objects.create(actor_id=actor.id, merchant_id=merchant.id, action='MERCHANT_STATUS', object_id=str(merchant.id),
                            details={'from': merchant.status, 'to': status, 'reason': reason})
    merchant.status = status
    merchant.save(update_fields=['status'])
    return {'id': merchant.id, 'status': status}


@transaction.atomic
def revoke_device(actor, device_id, reason, **owner):
    """owner : merchant_id pour un commerçant, owner pour un téléphone, rien pour l'équipe Kado."""
    device = Device.objects.select_for_update().filter(pk=device_id, revoked_at=None, **owner).first()
    if device is None:
        raise KadoError('NOT_FOUND')
    device.revoked_at = timezone.now()
    device.save(update_fields=['revoked_at'])
    if device.kind == Device.Kind.PHONE:
        # Téléphone perdu : toutes les sessions tombent, chacun se reconnecte avec un code.
        for token in OutstandingToken.objects.filter(user=device.owner, expires_at__gt=timezone.now()):
            BlacklistedToken.objects.get_or_create(token=token)
    AuditLog.objects.create(actor_id=actor.id, merchant_id=owner.get('merchant_id'), action='DEVICE_REVOKED',
                            object_id=device_id, details={'reason': reason})


def _mask(text):
    return text[:1] + '•' * 4 if text else ''


def find_client(actor, phone, reason):
    """Recherche par numéro complet, avec motif. L'assistance voit de quoi aider, pas qui est la personne."""
    user = User.objects.filter(phone=phone).first()
    AuditLog.objects.create(actor_id=actor.id, action='CLIENT_SEARCH', object_id=str(user.id) if user else 'inconnu', details={'endsWith': phone[-2:], 'reason': reason})
    if user is None:
        raise KadoError('NOT_FOUND')
    return {
        'id': user.id, 'name': f'{_mask(user.first_name)} {_mask(user.last_name)}'.strip() or 'Nom non renseigné',
        'isActive': user.is_active, 'createdAt': user.created_at, 'cards': user.cards.count(),
        'rewards': Reward.objects.filter(card__client=user, status='AVAILABLE').count(),
        'devices': [{'id': d.id, 'label': d.label, 'createdAt': d.created_at, 'revokedAt': d.revoked_at} for d in user.device_set.order_by('-created_at')],
    }


@transaction.atomic
def set_client_active(actor, user_id, active, reason):
    user = User.objects.select_for_update().filter(pk=user_id).first()
    # Un membre de l'équipe Kado se gère dans « Équipe et rôles », pas ici.
    if user is None or user.admin_role:
        raise KadoError('NOT_FOUND')
    user.is_active = active
    user.save(update_fields=['is_active'])
    AuditLog.objects.create(actor_id=actor.id, action='CLIENT_UNBLOCKED' if active else 'CLIENT_BLOCKED', object_id=str(user.id), details={'reason': reason})


@transaction.atomic
def set_plan(actor, merchant_id, plan, reason):
    merchant = Merchant.objects.select_for_update().filter(pk=merchant_id).first()
    if merchant is None:
        raise KadoError('NOT_FOUND')
    AuditLog.objects.create(actor_id=actor.id, merchant_id=merchant.id, action='PLAN_CHANGED', object_id=str(merchant.id),
                            details={'from': merchant.plan, 'to': plan, 'reason': reason})
    merchant.plan = plan
    merchant.save(update_fields=['plan'])


@transaction.atomic
def resolve_alert(actor, alert_id, reason):
    if not Alert.objects.filter(pk=alert_id, resolved_at=None).update(resolved_at=timezone.now()):
        raise KadoError('NOT_FOUND')
    AuditLog.objects.create(actor_id=actor.id, action='ALERT_RESOLVED', object_id=str(alert_id), details={'reason': reason})


@transaction.atomic
def set_admin_role(actor, phone, role, reason, email=None):
    user = User.objects.select_for_update().filter(phone=phone, is_active=True).first()
    if user is None:
        raise KadoError('NOT_FOUND')
    if user.pk == actor.pk:
        raise KadoError('FORBIDDEN')  # il reste ainsi toujours au moins un super administrateur
    email = (email or user.email) if role else None
    if role and not email:
        raise ValidationError({'email': ['Indiquez l’adresse e-mail : sans elle, cette personne ne pourrait pas entrer.']})
    if email and User.objects.filter(email=email).exclude(pk=user.pk).exists():
        raise KadoError('ALREADY_EXISTS')
    AuditLog.objects.create(actor_id=actor.id, action='ADMIN_ROLE', object_id=str(user.id), details={'from': user.admin_role, 'to': role, 'reason': reason})
    user.admin_role, user.email = role, email
    user.save(update_fields=['admin_role', 'email'])
