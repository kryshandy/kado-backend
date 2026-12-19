import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.module_loading import import_string
from rest_framework_simplejwt.tokens import RefreshToken

from common.errors import KadoError
from reminders.models import ReminderSettings

from .models import LoginCode, User

CODE_LIFETIME = timedelta(minutes=5)
MAX_ATTEMPTS = 5
MAX_CODES = 3
CODES_WINDOW = timedelta(minutes=15)


def _hash(phone, code):
    return salted_hmac('kado.login', f'{phone}:{code}', algorithm='sha256').hexdigest()


def send_login_code(phone):
    now = timezone.now()
    # Limité par numéro : chaque SMS coûte de l'argent et dérange son destinataire.
    if LoginCode.objects.filter(phone=phone, created_at__gt=now - CODES_WINDOW).count() >= MAX_CODES:
        raise KadoError('TOO_MANY_REQUESTS')
    code = f'{secrets.randbelow(1_000_000):06d}'
    LoginCode.objects.create(phone=phone, code_hash=_hash(phone, code), created_at=now)
    import_string(settings.SMS_BACKEND)().send(phone, f'{code} est votre code Kado. Ne le donnez à personne, même en caisse.')


def login_with_code(phone, code):
    """Connecte, ou crée le compte au premier passage."""
    with transaction.atomic():
        row = (LoginCode.objects.select_for_update()
               .filter(phone=phone, used=False, created_at__gt=timezone.now() - CODE_LIFETIME)
               .order_by('-id').first())
        valid = row is not None and row.attempts < MAX_ATTEMPTS and constant_time_compare(row.code_hash, _hash(phone, code))
        if row:
            row.attempts += 1
            row.used = valid
            row.save(update_fields=['attempts', 'used'])
    # L'erreur est levée après la transaction : sinon l'essai raté serait annulé et non compté.
    if not valid:
        raise KadoError('CODE_INCORRECT')
    user, created = User.objects.get_or_create(phone=phone)
    if not user.is_active:
        raise KadoError('FORBIDDEN')
    refresh = RefreshToken.for_user(user)
    return {'access': str(refresh.access_token), 'refresh': str(refresh), 'isNew': created}


@transaction.atomic
def delete_account(user):
    """Retire l'identité. Les achats restent dans la comptabilité des commerces, mais anonymes."""
    if user.jobs.filter(is_active=True).exists() or user.admin_role:
        raise KadoError('FORBIDDEN')  # quitter d'abord son équipe, pour ne pas laisser un commerce sans responsable
    user.phone = f'x{secrets.token_hex(7)}'
    user.first_name = user.last_name = user.sex = ''
    user.birth_date, user.is_active = None, False
    user.save()
    user.device_set.update(revoked_at=timezone.now())
    user.consent_set.all().delete()
    user.pushsubscription_set.all().delete()
    ReminderSettings.objects.filter(user=user).delete()
    user.events.all().delete()
