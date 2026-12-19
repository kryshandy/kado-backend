import logging

from django.core.exceptions import ValidationError as MalformedValue
from rest_framework import exceptions, status
from rest_framework.response import Response

logger = logging.getLogger('kado')

MESSAGES = {
    'INVALID_TOKEN': (400, 'Ce QR code n’est pas reconnu par Kado.'),
    'INVALID_INPUT': (400, 'Certaines informations sont incorrectes.'),
    'UNAUTHENTICATED': (401, 'Connectez-vous pour continuer.'),
    'CODE_INCORRECT': (400, 'Ce code est incorrect ou expiré.'),
    'FORBIDDEN': (403, 'Vous n’avez pas accès à cette action.'),
    'SELF_CREDIT_BLOCKED': (403, 'Un employé ne peut pas gagner de points dans son propre commerce.'),
    'MERCHANT_UNAVAILABLE': (403, 'Ce commerce n’est pas disponible pour le moment.'),
    'AMOUNT_TOO_HIGH': (403, 'Ce montant dépasse votre limite. Demandez à un responsable.'),
    'DEVICE_REVOKED': (403, 'Cet appareil n’est plus autorisé.'),
    'PLAN_LIMIT': (403, 'Votre abonnement ne le permet pas. Passez à l’offre supérieure.'),
    'NOT_FOUND': (404, 'Introuvable.'),
    'TICKET_USED': (409, 'Ce ticket a déjà été utilisé.'),
    'DEVICE_CLOCK': (409, 'L’heure de cet appareil est incorrecte. Réglez-la puis recommencez.'),
    'DEVICE_CONFLICT': (409, 'Cette vente ne correspond pas à celle déjà reçue. Un responsable doit vérifier.'),
    'CLIENT_CODE_STALE': (409, 'Le code du client a expiré. Scannez-le à nouveau.'),
    'REWARD_UNAVAILABLE': (409, 'Cette récompense n’est plus disponible.'),
    'ALREADY_REVERSED': (409, 'Cet achat est déjà annulé.'),
    'REWARD_ALREADY_USED': (409, 'Le cadeau débloqué par cet achat est déjà utilisé : l’achat ne peut plus être annulé.'),
    'ALREADY_EXISTS': (409, 'Cela existe déjà.'),
    'REFERENCE_CONFLICT': (409, 'Ce numéro existe déjà avec un autre montant.'),
    'REFUND_TOO_HIGH': (409, 'Le retour dépasse ce qui reste de cette vente.'),
    'TICKET_EXPIRED': (410, 'Ce ticket a expiré. Demandez au commerçant d’en générer un nouveau.'),
    'OFFLINE_TOO_OLD': (410, 'Ce ticket date de plus de 3 jours : il ne peut plus être ajouté.'),
    'LIMIT_REACHED': (429, 'Vous avez atteint la limite du jour chez ce commerçant.'),
    'STAFF_CAP_REACHED': (429, 'Plafond du jour atteint. Contactez le responsable.'),
    'TOO_MANY_REQUESTS': (429, 'Trop d’essais. Patientez quelques minutes.'),
}


class KadoError(Exception):
    """Refus métier attendu, montré tel quel à l'utilisateur."""

    def __init__(self, code):
        self.code = code
        self.status, self.message = MESSAGES[code]
        super().__init__(code)


def _response(code, details=None):
    http_status, message = MESSAGES[code]
    return Response({'error': {'code': code, 'message': message, 'details': details}}, status=http_status)


def exception_handler(exc, _context):
    """Toutes les erreurs sortent sous la même forme : { error: { code, message, details } }."""
    if isinstance(exc, KadoError):
        return _response(exc.code)
    if isinstance(exc, (exceptions.ValidationError, exceptions.ParseError)):
        return _response('INVALID_INPUT', exc.detail)
    if isinstance(exc, MalformedValue):  # un identifiant mal formé dans l'adresse, par exemple
        return _response('INVALID_INPUT')
    if isinstance(exc, (exceptions.NotAuthenticated, exceptions.AuthenticationFailed)):
        return _response('UNAUTHENTICATED')
    if isinstance(exc, exceptions.PermissionDenied):
        return _response('FORBIDDEN')
    if isinstance(exc, exceptions.Throttled):
        return _response('TOO_MANY_REQUESTS')
    if isinstance(exc, exceptions.APIException) and exc.status_code < status.HTTP_500_INTERNAL_SERVER_ERROR:
        return _response('NOT_FOUND')
    # Le détail va dans les journaux, jamais chez l'utilisateur.
    logger.error('Erreur inattendue', exc_info=exc)
    return Response({'error': {'code': 'INTERNAL', 'message': 'Une erreur est survenue. Réessayez.'}}, status=500)
