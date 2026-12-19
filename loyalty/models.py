import uuid

from django.conf import settings
from django.db import models

from merchants.models import Merchant


class Program(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'DRAFT'
        ACTIVE = 'ACTIVE'
        PAUSED = 'PAUSED'
        ENDED = 'ENDED'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(Merchant, models.PROTECT, related_name='programs')
    status = models.CharField(max_length=10, choices=Status, default=Status.DRAFT)


class ProgramVersion(models.Model):
    """Une règle publiée ne se modifie pas : on en publie une nouvelle version."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    program = models.ForeignKey(Program, models.PROTECT, related_name='versions')
    number = models.PositiveIntegerField()
    definition = models.JSONField()
    display_text = models.CharField(max_length=500)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    published_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['program', 'number'], name='program_version_number')]
