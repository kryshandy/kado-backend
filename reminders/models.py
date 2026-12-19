from datetime import time

from django.conf import settings
from django.db import models


class ReminderSettings(models.Model):
    """Ce que le client veut recevoir, et quand. Pas de ligne = aucun rappel."""

    class Frequency(models.TextChoices):
        DAILY = 'DAILY'
        WEEKLY = 'WEEKLY'
        MONTHLY = 'MONTHLY'  # le premier jour choisi du mois

    user = models.OneToOneField(settings.AUTH_USER_MODEL, models.CASCADE, primary_key=True, related_name='reminders')
    enabled = models.BooleanField(default=False)
    frequency = models.CharField(max_length=7, choices=Frequency, default=Frequency.WEEKLY)
    weekday = models.PositiveSmallIntegerField(default=6)  # 1 = lundi
    time = models.TimeField(default=time(10, 0))  # heure du Cameroun
    gifts = models.BooleanField(default=True)  # cadeaux qui expirent
    nearby = models.BooleanField(default=False)  # surveillé par le téléphone : sa position n'arrive jamais ici
    activity = models.BooleanField(default=False)  # accord pour garder son activité : voir activity/models.py
    updated_at = models.DateTimeField(auto_now=True)


class PushSubscription(models.Model):
    """Un navigateur qui accepte les notifications du site."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE)
    endpoint = models.URLField(max_length=500, unique=True)
    p256dh = models.CharField(max_length=90)
    auth = models.CharField(max_length=30)
    created_at = models.DateTimeField(auto_now_add=True)


class SentReminder(models.Model):
    """Au plus un rappel par jour et par client, même si la tâche tourne deux fois."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE)
    day = models.DateField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'day'], name='one_reminder_per_day')]
