"""Les cartes d'un client, telles que son téléphone les affiche."""
from django.db.models import Max
from django.utils import timezone

from sharing.models import Consent, Scope
from sharing.services import VISIT

from .models import Reward


def describe_cards(user):
    allowed = set(Consent.objects.filter(client=user, scope=Scope.NOTIFICATIONS, granted=True).values_list('merchant_id', flat=True))
    cards = (user.cards.select_related('merchant').prefetch_related('rewards', 'counters__program__versions', 'merchant__stores')
             .annotate(last_visit=Max('transactions__occurred_at', filter=VISIT)).order_by('created_at'))
    return [{**_describe(card), 'reminders': card.merchant_id in allowed, 'lastVisit': card.last_visit} for card in cards]


def _describe(card):
    programs = []
    for counter in card.counters.all():
        version = max(counter.program.versions.all(), key=lambda v: v.number)
        tiers = version.definition['tiers']
        programs.append({
            'name': version.definition['name'], 'unit': version.definition['counter']['type'], 'text': version.display_text,
            'value': counter.value, 'next': next((t['threshold'] for t in tiers if t['threshold'] > counter.value), tiers[-1]['threshold']),
        })
    return {
        'merchant': {'id': card.merchant_id, 'name': card.merchant.name, 'sector': card.merchant.sector, 'color': card.merchant.color, 'status': card.merchant.status},
        'clientNumber': card.client_number,
        'programs': programs,
        'rewards': [{'id': r.id, 'label': r.details['label'], 'expiresAt': r.expires_at, 'status': r.status}
                    for r in card.rewards.all() if r.status in (Reward.Status.AVAILABLE, Reward.Status.RESERVED) and r.expires_at > timezone.now()],
        'stores': [{'id': s.id, 'name': s.name, 'latitude': s.latitude, 'longitude': s.longitude} for s in card.merchant.stores.all()],
    }
