"""Calcul des points. Fonctions pures : aucune base, aucun réseau.

Le site web a la même logique en JavaScript pour l'aperçu instantané. Les deux sont
vérifiées avec les mêmes exemples : contrats/regles.json
"""


def is_eligible(definition, amount, store_id, weekday, time):
    """weekday : 1 = lundi. time : « HH:MM », heure du Cameroun."""
    c = definition['conditions']
    if amount < c['minAmount'] or weekday not in c['daysOfWeek']:
        return False
    if c['storeIds'] and store_id not in c['storeIds']:
        return False
    return not c['timeWindows'] or any(
        # Une plage peut passer minuit, par exemple 22:00 à 02:00.
        w['start'] <= time <= w['end'] if w['start'] <= w['end'] else time >= w['start'] or time <= w['end']
        for w in c['timeWindows']
    )


def increment(definition, amount):
    counter = definition['counter']
    if counter['type'] == 'STAMPS':
        return 1
    if counter['type'] == 'CUMULATIVE_AMOUNT':
        return amount
    points = amount // counter['per']['amount'] * counter['per']['points']
    return min(points, definition['limits'].get('maxPointsPerTransaction') or points)


# Au-delà, un seul achat donnerait des centaines de cadeaux : la règle est mal réglée, le surplus ne donne rien.
MAX_CYCLES = 20


def advance(definition, before, gained, rewarded=None):
    """Renvoie (nouvelle valeur, paliers débloqués).

    Le cycle se termine au DERNIER palier seulement. Sinon un programme à deux paliers
    (200 puis 500 points) reviendrait à zéro à 200 et n'atteindrait jamais 500.

    rewarded : la valeur jusqu'où les paliers ont déjà été récompensés. Elle diffère du compteur
    quand le commerçant vient de baisser un seuil que le client avait dépassé.
    """
    thresholds = [t['threshold'] for t in definition['tiers']]
    last, after, unlocked = thresholds[-1], before + gained, []
    rewarded = before if rewarded is None else rewarded
    for _ in range(MAX_CYCLES):
        unlocked += [i for i, t in enumerate(thresholds) if rewarded < t <= after]
        if after < last:
            return after, unlocked
        if definition['cycle'] == 'RESET':
            return 0, unlocked
        rewarded, after = 0, after - last
    return after % last, unlocked


def next_tier(definition, value):
    """Le palier que le client vise. None quand tout est atteint."""
    return next((t for t in definition['tiers'] if t['threshold'] > value), None)


def max_cost_percent(definition):
    """Part maximale du chiffre d'affaires rendue aux clients fidèles.

    Calculable sans hypothèse seulement pour une remise en % gagnée avec des tampons.
    """
    tiers = definition['tiers']
    if definition['counter']['type'] != 'STAMPS' or len(tiers) != 1 or tiers[0]['reward']['type'] != 'PERCENT_DISCOUNT':
        return None
    return round(tiers[0]['reward']['value'] / (tiers[0]['threshold'] + 1), 1)


def _number(n):
    return f'{n:,}'.replace(',', ' ')


def _plural(n, word):
    return f'{_number(n)} {word}{"s" if n > 1 and not word.endswith("s") else ""}'


DAYS = ['lundi', 'mardi', 'mercredi', 'jeudi', 'vendredi', 'samedi', 'dimanche']


def _gift(reward):
    limit = reward.get('maxDiscountAmount')
    return reward['label'] + (f', sans dépasser {_number(limit)} FCFA' if limit and reward['type'] == 'PERCENT_DISCOUNT' else '')


def _when(conditions):
    """Ce qui peut faire refuser un achat se lit sur la carte, pas à la caisse."""
    days, windows = conditions['daysOfWeek'], conditions['timeWindows']
    text = f' Jours : {", ".join(DAYS[d - 1] for d in days)}.' if len(days) < 7 else ''
    return text + (f' Heures : {", ".join(w["start"] + " à " + w["end"] for w in windows)}.' if windows else '')


def display_text(definition):
    """La phrase unique que voient le commerçant avant de publier et le client sur sa carte."""
    counter, tiers = definition['counter'], definition['tiers']
    minimum = definition['conditions']['minAmount']
    at_least = f' d’au moins {_number(minimum)} FCFA' if minimum else ''

    def rewards(unit):
        return ' ; '.join(f'{_plural(t["threshold"], unit)} = {_gift(t["reward"])}' for t in tiers)

    when = _when(definition['conditions'])
    floor = f' Achat minimum : {_number(minimum)} FCFA.' if minimum else ''
    if counter['type'] == 'POINTS':
        per = counter['per']
        return f'{_plural(per["points"], "point")} par {_number(per["amount"])} FCFA dépensés. {rewards("point")}.{floor}{when}'
    if counter['type'] == 'CUMULATIVE_AMOUNT':
        return ' ; '.join(f'Pour {_number(t["threshold"])} FCFA dépensés : {_gift(t["reward"])}' for t in tiers) + f'.{floor}{when}'
    if len(tiers) > 1:
        return f'À chaque {counter["unit"]}{at_least}, 1 tampon. {rewards("tampon")}.{when}'
    return f'Après {_plural(tiers[0]["threshold"], counter["unit"])}{at_least} : {_gift(tiers[0]["reward"])}.{when}'


def simulate(definition, amounts):
    """Rejoue des achats fictifs à la suite, sans rien écrire."""
    c = definition['conditions']
    store = c['storeIds'][0] if c['storeIds'] else None
    time = c['timeWindows'][0]['start'] if c['timeWindows'] else '12:00'
    value, steps = 0, []
    for amount in amounts:
        gained, rewards = 0, []
        if is_eligible(definition, amount, store, c['daysOfWeek'][0], time):
            gained = increment(definition, amount)
            value, unlocked = advance(definition, value, gained)
            rewards = [definition['tiers'][i]['reward']['label'] for i in unlocked]
        steps.append({'amount': amount, 'gained': gained, 'after': value, 'rewards': rewards})
    return {'text': display_text(definition), 'maxCostPercent': max_cost_percent(definition), 'steps': steps}
