from django.http import JsonResponse

from .errors import MESSAGES


def not_found(_request, exception=None):
    """Adresse inconnue : une réponse en français et en JSON, comme partout ailleurs."""
    http_status, message = MESSAGES['NOT_FOUND']
    return JsonResponse({'error': {'code': 'NOT_FOUND', 'message': message, 'details': None}}, status=http_status)


def broken(_request):
    return JsonResponse({'error': {'code': 'INTERNAL', 'message': 'Une erreur est survenue. Réessayez.', 'details': None}}, status=500)
