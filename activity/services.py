import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from common.days import local_day
from ledger.models import Card, Transaction
from reminders.models import ReminderSettings

from .models import DailyTotal, Event

KEEP = timedelta(days=180)
LATE = timedelta(days=30)  # un téléphone resté sans réseau peut envoyer son mois d'un coup
CLOCK = timedelta(minutes=10)  # horloge de téléphone un peu en avance
RETURN = timedelta(days=3)  # un achat dans ce délai compte comme un retour après le rappel
PERIOD = 30
MIN_PEOPLE = 5  # en dessous, un commerçant pourrait deviner de qui il s'agit

K = Event.Kind


def has_agreed(user):
    return ReminderSettings.objects.filter(user=user, activity=True).exists()


def record(user, source, rows):
    """rows : id, kind, at, merchantId. Sans accord, rien n'est gardé. Renvoie le nombre de lignes acceptées."""
    if not has_agreed(user):
        return 0
    now = timezone.now()
    shops = set(Card.objects.filter(client=user).values_list('merchant_id', flat=True))
    events = [
        Event(id=r['id'], user=user, kind=r['kind'], source=source, occurred_at=min(r['at'], now),
              merchant_id=r['merchantId'] if r.get('merchantId') in shops else None)
        for r in rows if now - LATE <= r['at'] <= now + CLOCK
    ]
    Event.objects.bulk_create(events, ignore_conflicts=True)
    return len(events)


def record_sent(user, message):
    """Rappel envoyé par le serveur vers le site : l'appareil ne peut pas le dire lui-même."""
    record(user, Event.Source.SITE, [{'id': uuid.uuid4(), 'kind': K.REMINDER_SENT, 'at': message['at'], 'merchantId': message['merchantId']}])


def forget(user):
    Event.objects.filter(user=user).delete()


@transaction.atomic
def summarize():
    """À lancer chaque nuit : refait les totaux du dernier mois, car des envois arrivent en retard, puis efface l'ancien."""
    start, _ = local_day(timezone.now() - LATE - timedelta(days=1))
    rows = (Event.objects.filter(occurred_at__gte=start).annotate(day=TruncDate('occurred_at'))
            .values('day', 'merchant_id', 'kind', 'source').annotate(count=Count('id')))
    DailyTotal.objects.filter(day__gte=timezone.localtime(start).date()).delete()
    DailyTotal.objects.bulk_create([DailyTotal(**r) for r in rows])
    erased, _ = Event.objects.filter(occurred_at__lt=timezone.now() - KEEP).delete()
    return erased


def _recent():
    return Event.objects.filter(occurred_at__gte=timezone.now() - timedelta(days=PERIOD))


def for_merchant(merchant):
    """Les rappels font-ils revenir ? Des totaux, jamais des noms."""
    back = Transaction.objects.filter(
        card__client=OuterRef('user'), card__merchant=merchant, kind=Transaction.Kind.GAIN, reversal=None,
        occurred_at__gt=OuterRef('occurred_at'), occurred_at__lte=OuterRef('occurred_at') + RETURN)
    events = _recent().filter(merchant=merchant)

    def line(sent, opened):
        found = events.filter(kind=sent).aggregate(people=Count('user', distinct=True), returned=Count('user', distinct=True, filter=Q(Exists(back))))
        if found['people'] < MIN_PEOPLE:
            return None
        return {**found, 'opened': events.filter(kind=opened).aggregate(n=Count('user', distinct=True))['n']}

    return {'days': PERIOD, 'minimum': MIN_PEOPLE, 'reminders': line(K.REMINDER_SENT, K.REMINDER_OPENED), 'nearby': line(K.NEARBY_SENT, K.NEARBY_OPENED)}


def for_team():
    recent = _recent()
    days = {r['day']: r for r in recent.annotate(day=TruncDate('occurred_at')).values('day').annotate(
        people=Count('user', distinct=True), reminders=Count('id', filter=Q(kind=K.REMINDER_SENT)), nearby=Count('id', filter=Q(kind=K.NEARBY_SENT)))}
    first = timezone.localdate() - timedelta(days=PERIOD - 1)
    kinds = dict(recent.values_list('kind').annotate(n=Count('id')))
    return {
        'agreed': ReminderSettings.objects.filter(activity=True, user__is_active=True).count(),
        'activePeople': recent.aggregate(n=Count('user', distinct=True))['n'],
        'totals': {k: kinds.get(k, 0) for k in K.values},
        'perDay': [{'day': d, **{k: days.get(d, {}).get(k, 0) for k in ('people', 'reminders', 'nearby')}} for d in (first + timedelta(days=i) for i in range(PERIOD))],
        'perMonth': list(DailyTotal.objects.annotate(month=TruncMonth('day')).values('month').annotate(
            opened=Sum('count', filter=Q(kind=K.APP_OPENED), default=0), reminders=Sum('count', filter=Q(kind=K.REMINDER_SENT), default=0),
            nearby=Sum('count', filter=Q(kind=K.NEARBY_SENT), default=0)).order_by('-month')[:24]),
        'storedEvents': Event.objects.count(),
        'keptDays': KEEP.days,
    }
