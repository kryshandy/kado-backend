"""Droits de l'équipe Kado.

Tout est possible dans l'administration, mais pas par une seule personne : le support ne
touche pas à l'argent, la finance ne voit pas les clients.
"""
from common.errors import KadoError

ROLES = {
    'SUPER_ADMIN': {'*'},
    'COMPLIANCE': {'overview.read', 'merchants.read', 'merchants.suspend', 'fraud.manage', 'devices.manage', 'api.manage', 'operations.read', 'operations.correct', 'audit.read'},
    'SUPPORT': {'overview.read', 'merchants.read', 'clients.assist', 'operations.read'},
    'FINANCE': {'overview.read', 'merchants.read', 'billing.manage'},
    'READER': {'overview.read', 'merchants.read'},
}


def require(user, permission):
    # Le rôle ne suffit pas : il faut être entré par la connexion de l'équipe, par e-mail.
    if not user.in_team_session or not ROLES.get(user.admin_role, set()) & {'*', permission}:
        raise KadoError('FORBIDDEN')
