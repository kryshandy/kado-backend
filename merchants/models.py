import uuid

from django.conf import settings
from django.db import models


class Merchant(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING'
        ACTIVE = 'ACTIVE'
        SUSPENDED = 'SUSPENDED'
        REJECTED = 'REJECTED'
        CLOSED = 'CLOSED'

    class Plan(models.TextChoices):
        FREE = 'FREE'
        PRO = 'PRO'
        BUSINESS = 'BUSINESS'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    sector = models.CharField(max_length=40)
    color = models.CharField(max_length=7, default='#016146')
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING, db_index=True)
    plan = models.CharField(max_length=10, choices=Plan, default=Plan.FREE)
    created_at = models.DateTimeField(auto_now_add=True)


class Store(models.Model):
    """Un magasin. Un supermarché en a plusieurs, chacun avec ses caisses."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(Merchant, models.PROTECT, related_name='stores')
    name = models.CharField(max_length=100)
    address = models.CharField(max_length=200, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True)
    phone = models.CharField(max_length=20, blank=True)  # celui de la boutique, visible de tous
    hours = models.CharField(max_length=120, blank=True)  # texte libre : « Lundi à samedi, 8 h à 19 h »


MAX_SALE = 10_000_000  # aucune vente au-dessus, même pour le propriétaire


class Staff(models.Model):
    class Role(models.TextChoices):
        CASHIER = 'CASHIER'
        SUPERVISOR = 'SUPERVISOR'  # chef de caisse : corrige et débloque, sans voir les clients
        MANAGER = 'MANAGER'
        OWNER = 'OWNER'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name='jobs')
    merchant = models.ForeignKey(Merchant, models.PROTECT, related_name='staff')
    store = models.ForeignKey(Store, models.PROTECT, null=True)
    role = models.CharField(max_length=10, choices=Role)
    code = models.CharField(max_length=8)  # matricule, écrit dans les tickets de caisse
    max_amount = models.PositiveIntegerField(default=200_000)
    daily_points_cap = models.PositiveIntegerField(default=2_000)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'merchant'], name='staff_once_per_merchant'),
            models.UniqueConstraint(fields=['merchant', 'code'], name='staff_code_per_merchant'),
        ]
