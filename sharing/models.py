from django.conf import settings
from django.db import models

from merchants.models import Merchant


class Scope(models.TextChoices):
    FIRST_NAME = 'FIRST_NAME'
    LAST_NAME = 'LAST_NAME'
    PHONE = 'PHONE'
    BIRTHDAY = 'BIRTHDAY'
    SEX = 'SEX'
    NOTIFICATIONS = 'NOTIFICATIONS'
    SMS = 'SMS'
    WHATSAPP = 'WHATSAPP'


class Consent(models.Model):
    """Un accord par information et par commerce. Pas de ligne = pas d'accord."""

    client = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE)
    merchant = models.ForeignKey(Merchant, models.PROTECT)
    scope = models.CharField(max_length=16, choices=Scope)
    granted = models.BooleanField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['client', 'merchant', 'scope'], name='one_consent_per_scope')]


class ConsentEvent(models.Model):
    """Preuve de chaque accord et de chaque retrait, en AJOUT SEUL."""

    client_id = models.UUIDField(db_index=True)
    merchant_id = models.UUIDField()
    scope = models.CharField(max_length=16)
    granted = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)
