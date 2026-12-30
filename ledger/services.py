"""Les cartes d'un client, telles que son téléphone les affiche."""
from django.db.models import Max
from django.utils import timezone

from loyalty.rules import next_tier
from sharing.models import Consent, Scope
from sharing.services import VISIT

from .models import Reward


def describe_cards(user):
    allowed = set(Consent.objects.filter(client=user, scope=Scope.NOTIFICATIONS, granted=True).values_list('merchant_id', flat=True))
    cards = (user.cards.select_related('merchant').prefetch_related('rewards', 'counters', 'merchant__programs__versions', 'merchant__stores')
             .annotate(last_visit=Max('transactions__occurred_at', filter=VISIT)).order_by('created_at'))
    return [{**_describe(card), 'reminders': card.merchant_id in allowed, 'lastVisit': card.last_visit} for card in cards]


def _describe(card):
    programs, values = [], {c.program_id: c.value for c in card.counters.all()}
    for program in sorted(card.merchant.programs.all(), key=lambda p: p.id):
        # Une règle active se montre dès l'ajout de la carte, avant le premier achat. Une règle arrêtée, seulement à qui l'a commencée.
        if not program.versions.all() or (program.id not in values and program.status != program.Status.ACTIVE):
            continue
        version, value = max(program.versions.all(), key=lambda v: v.number), values.get(program.id, 0)
        tier = next_tier(version.definition, value) or version.definition['tiers'][-1]
        programs.append({
            'name': version.definition['name'], 'unit': version.definition['counter']['type'], 'text': version.display_text,
            'value': value, 'next': tier['threshold'], 'nextReward': tier['reward']['label'],
        })
    # La règle la plus proche du cadeau d'abord : c'est elle que montre la carte.
    programs.sort(key=lambda p: -p['value'] / p['next'])
    now = timezone.now()
    return {
        'merchant': {'id': card.merchant_id, 'name': card.merchant.name, 'sector': card.merchant.sector, 'color': card.merchant.color, 'status': card.merchant.status},
        'clientNumber': card.client_number,
        'programs': programs,
        'rewards': [{'id': r.id, 'label': r.details['label'], 'expiresAt': r.expires_at,
                     # La caisse a scanné puis laissé passer les 10 minutes : le cadeau est de nouveau libre.
                     'status': r.status if r.status == Reward.Status.AVAILABLE or r.reserved_until > now else Reward.Status.AVAILABLE}
                    for r in card.rewards.all() if r.status in (Reward.Status.AVAILABLE, Reward.Status.RESERVED) and r.expires_at > now],
        'stores': [{'id': s.id, 'name': s.name, 'latitude': s.latitude, 'longitude': s.longitude} for s in card.merchant.stores.all()],
    }
