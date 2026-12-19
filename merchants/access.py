import uuid

from common.errors import KadoError

from .models import Staff

R = Staff.Role
CASH_DESK = (R.CASHIER, R.SUPERVISOR, R.MANAGER, R.OWNER)
CORRECTION = (R.SUPERVISOR, R.MANAGER, R.OWNER)
MANAGEMENT = (R.MANAGER, R.OWNER)


def current_staff(request, roles):
    """Cloisonnement : le commerce vient du rattachement en base, jamais de la requête seule."""
    jobs = Staff.objects.select_related('merchant').filter(user=request.user, is_active=True, role__in=roles)
    merchant_id = request.headers.get('X-Kado-Merchant')
    if merchant_id:
        try:
            jobs = jobs.filter(merchant_id=uuid.UUID(merchant_id))
        except ValueError as exc:
            raise KadoError('FORBIDDEN') from exc
    found = list(jobs[:2])
    # Sans en-tête, on n'accepte que les personnes rattachées à un seul commerce.
    if len(found) != 1:
        raise KadoError('FORBIDDEN')
    return found[0]
