import secrets

from django.conf import settings
from django.db import models

from merchants.models import Merchant, Store


def device_id():
    return secrets.token_urlsafe(9)  # 12 caractères : court, pour garder un QR facile à lire


class Device(models.Model):
    """Appareil autorisé à signer sans réseau. Sa clé privée ne le quitte jamais."""

    class Kind(models.TextChoices):
        TERMINAL = 'TERMINAL'
        PHONE = 'PHONE'

    id = models.CharField(primary_key=True, max_length=12, default=device_id, editable=False)
    kind = models.CharField(max_length=8, choices=Kind)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, null=True)
    merchant = models.ForeignKey(Merchant, models.PROTECT, null=True, related_name='terminals')
    store = models.ForeignKey(Store, models.PROTECT, null=True)
    label = models.CharField(max_length=60)
    public_key = models.CharField(max_length=90)
    max_amount = models.PositiveIntegerField(default=200_000)
    last_sync_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
