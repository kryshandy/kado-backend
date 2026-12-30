import secrets
from datetime import timedelta

from django.conf import settings
from django.core.mail import get_connection, send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.module_loading import import_string
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.utils import datetime_from_epoch

from backoffice.models import AuditLog
from common.errors import KadoError
from reminders.models import ReminderSettings

from .authentication import TEAM
from .essai import trial_code
from .mail import NotConfigured
from .models import LoginCode, User

CODE_LIFETIME = timedelta(minutes=5)
MAX_ATTEMPTS = 5
MAX_CODES = 3
CODES_WINDOW = timedelta(minutes=15)


def _hash(target, code):
    return salted_hmac('kado.login', f'{target}:{code}', algorithm='sha256').hexdigest()


def _new_code(target):
    now = timezone.now()
    # Limité par destinataire : chaque SMS coûte de l'argent, et chaque message dérange.
    if LoginCode.objects.filter(target=target, created_at__gt=now - CODES_WINDOW).count() >= MAX_CODES:
        raise KadoError('TOO_MANY_REQUESTS')
    code = trial_code(target) or f'{secrets.randbelow(1_000_000):06d}'
    LoginCode.objects.create(target=target, code_hash=_hash(target, code), created_at=now)
    return code


def _check_code(target, code):
    with transaction.atomic():
        row = (LoginCode.objects.select_for_update()
               .filter(target=target, used=False, created_at__gt=timezone.now() - CODE_LIFETIME)
               .order_by('-id').first())
        valid = row is not None and row.attempts < MAX_ATTEMPTS and constant_time_compare(row.code_hash, _hash(target, code))
        if row:
            row.attempts += 1
            row.used = valid
            row.save(update_fields=['attempts', 'used'])
    # L'erreur est levée après la transaction : sinon l'essai raté serait annulé et non compté.
    if not valid:
        raise KadoError('CODE_INCORRECT')


def send_login_code(phone):
    code = _new_code(phone)
    if trial_code(phone):
        return  # personne au bout de ce numéro
    import_string(settings.SMS_BACKEND)().send(phone, f'{code} est votre code Kado. Ne le donnez à personne, même en caisse.')


def login_with_code(phone, code):
    """Connecte, ou crée le compte au premier passage."""
    _check_code(phone, code)
    user, created = User.objects.get_or_create(phone=phone)
    if not user.is_active:
        raise KadoError('FORBIDDEN')
    refresh = RefreshToken.for_user(user)
    return {'access': str(refresh.access_token), 'refresh': str(refresh), 'isNew': created}


def _team_member(email):
    return User.objects.filter(email=email, is_active=True).exclude(admin_role='').first()


def send_team_code(email):
    code = _new_code(email)
    if trial_code(email):
        return
    mailer = get_connection()
    if _team_member(email) is None:
        # Rien ne part, et la réponse ne dit pas que l'adresse est inconnue. Un serveur d'envoi absent reste une erreur pour tous.
        if isinstance(mailer, NotConfigured):
            mailer.send_messages([])
        return
    send_mail('Votre code Kado', f'{code} est votre code pour ouvrir l’administration de Kado. Il sert une fois, pendant 5 minutes.\n\n'
              'Vous n’avez rien demandé ? Ne donnez ce code à personne et prévenez un super administrateur.', None, [email], connection=mailer)


def login_team(email, code):
    """Session courte, la seule qui ouvre l'administration. Ne crée jamais de compte."""
    _check_code(email, code)
    user = _team_member(email)
    if user is None:
        raise KadoError('CODE_INCORRECT')
    refresh = RefreshToken.for_user(user)
    refresh.set_exp(lifetime=settings.TEAM_SESSION_LIFETIME)
    # for_user a déjà noté ce jeton avec sa durée normale : sa liste de blocage suit la durée réelle.
    OutstandingToken.objects.filter(jti=refresh['jti']).update(expires_at=datetime_from_epoch(refresh['exp']))
    refresh[TEAM] = user.email
    AuditLog.objects.create(actor_id=user.id, action='TEAM_LOGIN', object_id=str(user.id))
    return {'access': str(refresh.access_token), 'refresh': str(refresh)}


@transaction.atomic
def delete_account(user):
    """Retire l'identité. Les achats restent dans la comptabilité des commerces, mais anonymes."""
    if user.admin_role:
        raise KadoError('TEAM_ACCOUNT')
    jobs = user.jobs.filter(is_active=True)
    if jobs.filter(role='OWNER').exclude(merchant__status__in=['REJECTED', 'CLOSED']).exists():
        raise KadoError('OWNER_ACCOUNT')  # un commerce ouvert ne reste pas sans responsable
    for job in jobs:  # un employé part librement : il n'a pas toujours choisi d'être ajouté
        AuditLog.objects.create(actor_id=user.id, merchant_id=job.merchant_id, action='STAFF_UPDATED', object_id=str(job.id), details={'is_active': False})
    jobs.update(is_active=False)
    user.phone = f'x{secrets.token_hex(7)}'
    user.first_name = user.last_name = user.sex = ''
    user.birth_date, user.is_active = None, False
    user.save()
    user.device_set.update(revoked_at=timezone.now())
    user.consent_set.all().delete()
    user.pushsubscription_set.all().delete()
    ReminderSettings.objects.filter(user=user).delete()
    user.events.all().delete()
