import uuid

from django.conf import settings
from django.db import models

from loyalty.models import Program, ProgramVersion
from merchants.models import Merchant, Staff, Store


class Card(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name='cards')
    merchant = models.ForeignKey(Merchant, models.PROTECT, related_name='cards')
    client_number = models.PositiveIntegerField()  # montré au commerçant tant que le client ne partage rien
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['client', 'merchant'], name='one_card_per_shop')]


class Counter(models.Model):
    card = models.ForeignKey(Card, models.PROTECT, related_name='counters')
    program = models.ForeignKey(Program, models.PROTECT)
    value = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['card', 'program'], name='one_counter_per_program')]


class Ticket(models.Model):
    """Une vente qui attend son client. Créée en ligne par le serveur, ou hors ligne par une caisse."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(Merchant, models.PROTECT)
    store = models.ForeignKey(Store, models.PROTECT, null=True)
    staff = models.ForeignKey(Staff, models.PROTECT, null=True)
    device = models.ForeignKey('offline.Device', models.PROTECT, null=True)
    sequence = models.PositiveBigIntegerField(null=True)
    receipt_number = models.CharField(max_length=32, blank=True)
    amount = models.PositiveIntegerField()
    occurred_at = models.DateTimeField()  # l'achat
    received_at = models.DateTimeField()  # l'arrivée sur le serveur
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)
    used_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, null=True)
    client_code = models.CharField(max_length=64, null=True, unique=True, editable=False)  # empreinte du code client scanné : il ne sert qu'une fois

    class Meta:
        constraints = [
            # Une vente hors ligne peut être envoyée dix fois, par le client et par la caisse : une seule ligne.
            models.UniqueConstraint(fields=['device', 'sequence'], name='one_ticket_per_offline_sale'),
        ]


class Transaction(models.Model):
    """Registre en AJOUT SEUL : un déclencheur PostgreSQL refuse UPDATE et DELETE."""

    class Kind(models.TextChoices):
        GAIN = 'GAIN'
        REVERSAL = 'REVERSAL'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    card = models.ForeignKey(Card, models.PROTECT, related_name='transactions')
    ticket = models.OneToOneField(Ticket, models.PROTECT, null=True)
    staff = models.ForeignKey(Staff, models.PROTECT, null=True)
    kind = models.CharField(max_length=10, choices=Kind)
    amount = models.PositiveIntegerField()
    occurred_at = models.DateTimeField()
    reverses = models.OneToOneField('self', models.PROTECT, null=True, related_name='reversal')
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=['card', 'occurred_at']), models.Index(fields=['staff', 'occurred_at'])]


class LedgerEntry(models.Model):
    """Registre en AJOUT SEUL : ce que chaque achat a changé, programme par programme."""

    transaction = models.ForeignKey(Transaction, models.PROTECT, related_name='entries')
    version = models.ForeignKey(ProgramVersion, models.PROTECT)
    gained = models.BigIntegerField()
    counter_before = models.PositiveBigIntegerField()
    counter_after = models.PositiveBigIntegerField()


class Reward(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = 'AVAILABLE'
        RESERVED = 'RESERVED'  # scannée en caisse, attend la confirmation du client
        USED = 'USED'
        CANCELLED = 'CANCELLED'  # l'achat qui l'avait débloquée a été annulé

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    card = models.ForeignKey(Card, models.PROTECT, related_name='rewards')
    transaction = models.ForeignKey(Transaction, models.PROTECT, related_name='rewards')
    details = models.JSONField()  # copie de la récompense promise : la règle peut changer, pas la promesse
    status = models.CharField(max_length=10, choices=Status, default=Status.AVAILABLE)
    reserved_by = models.ForeignKey(Staff, models.PROTECT, null=True)
    reserved_until = models.DateTimeField(null=True)
    used_at = models.DateTimeField(null=True)
    expires_at = models.DateTimeField()
