import uuid

from django.db import models


class AuditLog(models.Model):
    """Journal en AJOUT SEUL : qui a fait quoi, quand et pourquoi."""

    actor_id = models.UUIDField(db_index=True)
    merchant_id = models.UUIDField(null=True, db_index=True)
    action = models.CharField(max_length=40)
    object_id = models.CharField(max_length=40)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class Alert(models.Model):
    class Kind(models.TextChoices):
        DEVICE_CONFLICT = 'DEVICE_CONFLICT'  # même numéro de vente, autre contenu
        SAME_CASHIER = 'SAME_CASHIER'  # un caissier crédite toujours le même client
        OWNER_OFFLINE = 'OWNER_OFFLINE'  # grosse vente sans réseau au nom du propriétaire : c'est l'appareil qui le dit

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey('merchants.Merchant', models.PROTECT)
    kind = models.CharField(max_length=20, choices=Kind)
    details = models.JSONField()
    resolved_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
