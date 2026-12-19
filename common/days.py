from datetime import datetime, time, timedelta

from django.utils import timezone


def local_day(moment: datetime) -> tuple[datetime, datetime]:
    """Début et fin du jour camerounais qui contient ce moment (TIME_ZONE = Africa/Douala)."""
    start = timezone.make_aware(datetime.combine(timezone.localtime(moment).date(), time.min))
    return start, start + timedelta(days=1)
