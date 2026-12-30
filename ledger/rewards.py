"""Utiliser une récompense : le client montre, la caisse scanne, puis l'un des deux confirme."""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from backoffice.models import AuditLog
from common.errors import KadoError
from common.tokens import read_server_token, seal_server_token

from .models import Reward


def _locked(**filters):
    reward = Reward.objects.select_for_update(of=('self',)).select_related('card').filter(**filters).first()
    if reward is None:
        raise KadoError('NOT_FOUND')
    now = timezone.now()
    # Le client n'a jamais confirmé : la réservation tombe d'elle-même.
    if reward.status == Reward.Status.RESERVED and reward.reserved_until <= now:
        reward.status = Reward.Status.AVAILABLE
    if reward.status in (Reward.Status.USED, Reward.Status.CANCELLED) or reward.expires_at <= now:
        raise KadoError('REWARD_UNAVAILABLE')
    return reward, now


@transaction.atomic
def show(client, reward_id):
    reward, now = _locked(pk=reward_id, card__client=client)
    expires = now + settings.REWARD_CODE_LIFETIME
    return {'token': seal_server_token('R', {'id': str(reward.id), 'x': int(expires.timestamp())}),
            'label': reward.details['label'], 'expiresAt': expires}


@transaction.atomic
def reserve(merchant_id, token, staff=None):
    payload = read_server_token(token, 'R')
    if payload['x'] < timezone.now().timestamp():
        raise KadoError('REWARD_CODE_EXPIRED')
    if not Reward.objects.filter(pk=payload['id'], card__merchant_id=merchant_id).exists():
        raise KadoError('REWARD_ELSEWHERE')
    reward, now = _locked(pk=payload['id'], card__merchant_id=merchant_id)
    if reward.status == Reward.Status.RESERVED:  # même pour le même compte : ouvert sur deux caisses, il le remettrait deux fois
        raise KadoError('REWARD_RESERVED')
    reward.status, reward.reserved_by, reward.reserved_until = Reward.Status.RESERVED, staff, now + settings.REWARD_CODE_LIFETIME
    reward.save(update_fields=['status', 'reserved_by', 'reserved_until'])
    return {'rewardId': reward.id, 'reward': reward.details, 'status': reward.status}


def _finish(reward, now, actor):
    reward.status, reward.used_at = Reward.Status.USED, now
    reward.save(update_fields=['status', 'used_at'])
    AuditLog.objects.create(actor_id=actor.id, merchant_id=reward.card.merchant_id, action='REWARD_USED', object_id=str(reward.id))
    return {'rewardId': reward.id, 'status': reward.status}


@transaction.atomic
def confirm(client, reward_id):
    reward, now = _locked(pk=reward_id, card__client=client)
    if reward.status != Reward.Status.RESERVED:
        raise KadoError('REWARD_UNAVAILABLE')
    return _finish(reward, now, client)


@transaction.atomic
def release(staff, reward_id):
    """« Pas maintenant » : le client retrouve son cadeau tout de suite."""
    reward = Reward.objects.select_for_update().filter(pk=reward_id, card__merchant_id=staff.merchant_id).first()
    if reward is None:
        raise KadoError('NOT_FOUND')
    if reward.status == Reward.Status.RESERVED and reward.reserved_by_id == staff.id:
        reward.status, reward.reserved_by, reward.reserved_until = Reward.Status.AVAILABLE, None, None
        reward.save(update_fields=['status', 'reserved_by', 'reserved_until'])


def follow(merchant_id, reward_id):
    """La caisse regarde si le client a confirmé. Une réservation dépassée ne compte plus."""
    reward = Reward.objects.filter(pk=reward_id, card__merchant_id=merchant_id).first()
    if reward is None:
        raise KadoError('NOT_FOUND')
    lapsed = reward.status == Reward.Status.RESERVED and reward.reserved_until <= timezone.now()
    return {'rewardId': reward.id, 'status': Reward.Status.AVAILABLE if lapsed else reward.status}


@transaction.atomic
def deliver(merchant_id, actor, reward_id):
    """La caisse a remis le cadeau. Sans cela, un client qui ne confirme pas pourrait s'en resservir."""
    reward = Reward.objects.filter(pk=reward_id, card__merchant_id=merchant_id, status=Reward.Status.USED).first()
    if reward:
        return {'rewardId': reward.id, 'status': reward.status}  # le client a confirmé le premier
    reward, now = _locked(pk=reward_id, card__merchant_id=merchant_id)
    if reward.status != Reward.Status.RESERVED:
        raise KadoError('REWARD_UNAVAILABLE')
    return _finish(reward, now, actor)
