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
    return min(points, definition['limits']['maxPointsPerTransaction'] or points)


def advance(definition, before, gained):
    """Renvoie (nouvelle valeur, paliers débloqués).

    Le cycle se termine au DERNIER palier seulement. Sinon un programme à deux paliers
    (200 puis 500 points) reviendrait à zéro à 200 et n'atteindrait jamais 500.
    """
    thresholds = [t['threshold'] for t in definition['tiers']]
    last, after, unlocked = thresholds[-1], before + gained, []
    while True:
        unlocked += [i for i, t in enumerate(thresholds) if before < t <= after]
        if after < last:
            return after, unlocked
        if definition['cycle'] == 'RESET':
            return 0, unlocked
        before, after = 0, after - last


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


def display_text(definition):
    """La phrase unique que voient le commerçant avant de publier et le client sur sa carte."""
    counter, tiers = definition['counter'], definition['tiers']
    minimum = definition['conditions']['minAmount']
    at_least = f' d’au moins {_number(minimum)} FCFA' if minimum else ''

    def rewards(unit):
        return ' ; '.join(f'{_plural(t["threshold"], unit)} = {t["reward"]["label"]}' for t in tiers)

    if counter['type'] == 'POINTS':
        per = counter['per']
        return f'{_plural(per["points"], "point")} par {_number(per["amount"])} FCFA dépensés. {rewards("point")}.'
    if counter['type'] == 'CUMULATIVE_AMOUNT':
        return ' ; '.join(f'Pour {_number(t["threshold"])} FCFA dépensés : {t["reward"]["label"]}' for t in tiers) + '.'
    if len(tiers) > 1:
        return f'À chaque {counter["unit"]}{at_least}, 1 tampon. {rewards("tampon")}.'
    return f'Après {_plural(tiers[0]["threshold"], counter["unit"])}{at_least} : {tiers[0]["reward"]["label"]}.'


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
