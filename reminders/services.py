from datetime import datetime, timedelta

from django.utils import timezone

from activity.services import record_sent
from ledger.services import describe_cards

from .models import PushSubscription, ReminderSettings, SentReminder
from .push import send
from .rules import plan

# Une tâche en retard rattrape une demi-heure, pas plus : un rappel du matin n'arrive jamais le soir.
CATCH_UP = timedelta(minutes=30)
PREVIEW = timedelta(days=62)  # assez pour voir le prochain rappel mensuel


def as_rules(prefs):
    """Ce que l'appareil reçoit."""
    return {'enabled': prefs.enabled, 'frequency': prefs.frequency, 'weekday': prefs.weekday, 'time': prefs.time.strftime('%H:%M'), 'gifts': prefs.gifts, 'nearby': prefs.nearby, 'activity': prefs.activity}


def settings_of(user):
    return ReminderSettings.objects.filter(user=user).first() or ReminderSettings(user=user)


def next_reminder(user, prefs):
    now = timezone.now()
    return next(iter(plan(describe_cards(user), as_rules(prefs), now, now + PREVIEW)), None)


def send_due(now=None):
    """À lancer toutes les minutes. Renvoie le nombre de clients prévenus."""
    now, count = now or timezone.now(), 0
    waiting = ReminderSettings.objects.filter(enabled=True, user__is_active=True, user__pushsubscription__isnull=False).select_related('user').distinct()
    for prefs in waiting.iterator():
        # Régler ses rappels à 10 h 05 ne fait pas partir celui de 10 h.
        start = max(now - CATCH_UP, prefs.updated_at)
        # L'heure d'abord : inutile de lire les cartes de tout le monde à chaque minute.
        local = timezone.localtime(now)
        due = timezone.make_aware(datetime.combine(local.date(), prefs.time))
        if not start < due <= now:
            continue
        for message in plan(describe_cards(prefs.user), as_rules(prefs), start, now):
            sent, created = SentReminder.objects.get_or_create(user=prefs.user, day=message['at'].date())
            if not created:
                continue
            if any([send(s, message) for s in PushSubscription.objects.filter(user=prefs.user)]):
                count += 1
                record_sent(prefs.user, message)
            else:
                sent.delete()  # rien n'est parti : la minute suivante réessaie
    SentReminder.objects.filter(day__lt=now.date() - timedelta(days=40)).delete()
    return count
