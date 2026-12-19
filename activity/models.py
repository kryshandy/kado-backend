from django.conf import settings
from django.db import models

from merchants.models import Merchant


class Event(models.Model):
    """Ce qu'un client fait de Kado, s'il a donné son accord. Jamais de position GPS.

    Effacé après 180 jours, ou dès que le client retire son accord.
    """

    class Kind(models.TextChoices):
        APP_OPENED = 'APP_OPENED'
        REMINDER_SENT = 'REMINDER_SENT'
        REMINDER_OPENED = 'REMINDER_OPENED'
        NEARBY_SENT = 'NEARBY_SENT'  # « vous passez à côté de… » : la boutique est connue, pas l'endroit
        NEARBY_OPENED = 'NEARBY_OPENED'

    class Source(models.TextChoices):
        APP = 'APP'
        SITE = 'SITE'

    id = models.UUIDField(primary_key=True, editable=False)  # choisi par l'appareil : un envoi répété ne compte qu'une fois
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name='events')
    merchant = models.ForeignKey(Merchant, models.CASCADE, null=True)
    kind = models.CharField(max_length=15, choices=Kind)
    source = models.CharField(max_length=4, choices=Source)
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['merchant', 'kind', 'occurred_at']), models.Index(fields=['occurred_at'])]


class DailyTotal(models.Model):
    """Totaux d'un jour. Ils ne désignent personne : ils sont gardés sans limite de temps."""

    day = models.DateField()
    merchant = models.ForeignKey(Merchant, models.CASCADE, null=True)
    kind = models.CharField(max_length=15, choices=Event.Kind)
    source = models.CharField(max_length=4, choices=Event.Source)
    count = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['day', 'merchant', 'kind', 'source'], name='one_total_per_day', nulls_distinct=False)]
