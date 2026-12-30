import hashlib
import secrets
import uuid

from django.conf import settings
from django.db import models

from merchants.models import Merchant, Store


def digest(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


class ApiKey(models.Model):
    """Relie le logiciel de caisse d'un magasin à Kado. La clé complète n'est montrée qu'une fois."""

    is_authenticated = True  # attendu par Django REST Framework

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(Merchant, models.PROTECT, related_name='api_keys')
    store = models.ForeignKey(Store, models.PROTECT)
    label = models.CharField(max_length=60)
    prefix = models.CharField(max_length=12)  # pour la reconnaître dans une liste
    digest = models.CharField(max_length=64, unique=True)
    max_amount = models.PositiveIntegerField(default=1_000_000)
    created_by = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)

    @staticmethod
    def generate():
        return f'kado_{secrets.token_urlsafe(32)}'


class Sale(models.Model):
    """Une vente d'un logiciel extérieur, connue par SON numéro de ticket."""

    merchant = models.ForeignKey(Merchant, models.PROTECT)
    store = models.ForeignKey(Store, models.PROTECT)
    reference = models.CharField(max_length=64)
    amount = models.PositiveIntegerField()
    refunded = models.PositiveIntegerField(default=0)
    occurred_at = models.DateTimeField(db_index=True)
    ticket = models.OneToOneField('ledger.Ticket', models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['store', 'reference'], name='one_sale_per_reference')]


class Refund(models.Model):
    sale = models.ForeignKey(Sale, models.PROTECT, related_name='refunds')
    reference = models.CharField(max_length=64)
    amount = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['sale', 'reference'], name='one_refund_per_reference')]


class ReceiptClaim(models.Model):
    """Le client a saisi son numéro de ticket avant que le magasin n'envoie ses ventes."""

    client = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    store = models.ForeignKey(Store, models.PROTECT)
    reference = models.CharField(max_length=64)
    amount = models.PositiveIntegerField()
    corrections = models.PositiveSmallIntegerField(default=0, db_default=0)  # l'ancienne version du serveur, encore en service pendant une mise à jour, ne connaît pas ce champ
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['client', 'store', 'reference'], name='one_claim_per_receipt')]
