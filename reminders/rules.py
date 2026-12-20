"""Quels rappels envoyer, et quand. Fonctions pures : aucune base, aucun réseau.

L'application mobile a la même logique en Dart, car elle programme ses rappels elle-même,
sans réseau. Les deux sont vérifiées avec les mêmes exemples : contrats/rappels.json

Règles : au plus un rappel par jour, seulement pour les boutiques autorisées par le client,
et rien du tout quand il n'y a rien d'utile à dire.
"""
import re
from datetime import datetime, time, timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

ABSENT = timedelta(days=30)
GIFT_WARNINGS = (7, 1)  # jours avant l'expiration
EARLIEST, LATEST = time(8, 0), time(20, 0)  # personne n'est dérangé la nuit
MONTHS = ('janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre')


def _moment(value):
    return timezone.localtime(parse_datetime(value) if isinstance(value, str) else value)


def _date(moment):
    return f'{moment.day} {MONTHS[moment.month - 1]}'


def _amount(n, unit):
    number = f'{n:,}'.replace(',', ' ')
    if unit == 'CUMULATIVE_AMOUNT':
        return f'{number} FCFA'
    return f'{number} {"tampon" if unit == "STAMPS" else "point"}{"s" if n > 1 else ""}'


def _gifts(cards, at):
    """Cadeaux encore valables à ce moment, le plus pressé d'abord."""
    gifts = [{'label': r['label'], 'shop': c['merchant']['name'], 'merchantId': c['merchant']['id'], 'expires': _moment(r['expiresAt'])} for c in cards for r in c['rewards']]
    return sorted((g for g in gifts if g['expires'] > at), key=lambda g: g['expires'])


def _capital(text):
    return text[:1].upper() + text[1:]


def _at(shop):
    """« chez Jus Baobab », mais jamais « chez Chez Mama Ngono »."""
    return 'chez ' + re.sub(r'^chez ', '', shop, flags=re.IGNORECASE)


def _message(title, body, path, merchant_id):
    return {'title': title, 'body': body, 'path': path, 'merchantId': merchant_id}


def _expiring(gifts, day):
    """Un cadeau à 7 jours ou à 1 jour de sa fin."""
    due = [g for g in gifts if (g['expires'].date() - day).days in GIFT_WARNINGS]
    if not due:
        return None
    first = due[0]
    if len(due) > 1:
        return _message(f'{len(due)} cadeaux expirent bientôt', f'Le premier, {first["label"]} {_at(first["shop"])}, le {_date(first["expires"])}.', '/app/cadeaux', first['merchantId'])
    left = (first['expires'].date() - day).days
    return _message(f'Votre cadeau expire {"demain" if left == 1 else f"dans {left} jours"}', f'{_capital(first["label"])} {_at(first["shop"])}.', '/app/cadeaux', first['merchantId'])


def _periodic(cards, gifts, at):
    """Un seul sujet, le plus utile : un cadeau, sinon un cadeau proche, sinon une boutique oubliée."""
    if gifts:
        first = gifts[0]
        if len(gifts) > 1:
            return _message(f'{len(gifts)} cadeaux vous attendent', f'Le premier, {first["label"]} {_at(first["shop"])}, expire le {_date(first["expires"])}.', '/app/cadeaux', first['merchantId'])
        return _message('Un cadeau vous attend', f'{_capital(first["label"])} {_at(first["shop"])}, jusqu’au {_date(first["expires"])}.', '/app/cadeaux', first['merchantId'])

    started = [(p['value'] / p['next'], c, p) for c in cards for p in c['programs'] if p['next'] / 2 <= p['value'] < p['next']]
    if started:
        _, card, program = max(started, key=lambda s: s[0])
        return _message('Votre cadeau approche', f'Encore {_amount(program["next"] - program["value"], program["unit"])} {_at(card["merchant"]["name"])}.', f'/app/cartes/{card["merchant"]["id"]}', card['merchant']['id'])

    absent = [(_moment(c['lastVisit']), c) for c in cards if c['lastVisit'] and c['programs'] and _moment(c['lastVisit']) <= at - ABSENT]
    if absent:
        _, card = max(absent, key=lambda a: a[0])
        return _message(f'{card["merchant"]["name"]} vous attend', card['programs'][0]['text'], f'/app/cartes/{card["merchant"]["id"]}', card['merchant']['id'])
    return None


def _is_periodic_day(prefs, day):
    if prefs['frequency'] == 'DAILY':
        return True
    return day.isoweekday() == prefs['weekday'] and (prefs['frequency'] == 'WEEKLY' or day.day <= 7)


def plan(cards, prefs, start, end):
    """Les rappels prévus après start et jusqu'à end compris."""
    if not prefs['enabled']:
        return []
    cards = [c for c in cards if c['reminders'] and c['merchant']['status'] == 'ACTIVE']
    start, end = _moment(start), _moment(end)
    hour, day, found = time.fromisoformat(prefs['time']), start.date(), []
    while day <= end.date():
        at = timezone.make_aware(datetime.combine(day, hour))
        if start < at <= end:
            gifts = _gifts(cards, at)
            message = (prefs['gifts'] and _expiring(gifts, day)) or (_is_periodic_day(prefs, day) and _periodic(cards, gifts, at))
            if message:
                found.append({'at': at, **message})
        day += timedelta(days=1)
    return found
