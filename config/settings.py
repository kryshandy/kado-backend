from datetime import timedelta
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()
environ.Env.read_env(BASE_DIR / '.env')

DEBUG = env.bool('DEBUG', False)


def secret(name, default=environ.Env.NOTSET):
    value = env(name, default=default)
    # Mieux vaut refuser de démarrer que tourner avec un secret absent ou faible.
    if value and len(value) < 32:
        raise ImproperlyConfigured(f'{name} : au moins 32 caractères aléatoires')
    return value


SECRET_KEY = secret('SECRET_KEY')
TICKET_SECRET = secret('TICKET_SECRET')
TICKET_SECRET_PREVIOUS = secret('TICKET_SECRET_PREVIOUS', '')
if not SECRET_KEY or not TICKET_SECRET or SECRET_KEY == TICKET_SECRET:
    raise ImproperlyConfigured('SECRET_KEY et TICKET_SECRET sont obligatoires et différents')

ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=[])
PUBLIC_URL = env('PUBLIC_URL', default='http://localhost:5173')

INSTALLED_APPS = [
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'corsheaders',
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist',
    'accounts',
    'merchants',
    'loyalty',
    'ledger',
    'offline',
    'sharing',
    'backoffice',
    'partner',
    'reminders',
    'activity',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'common.methods.ReadThroughPostMiddleware',
]

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'
AUTH_USER_MODEL = 'accounts.User'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

DATABASES = {'default': env.db('DATABASE_URL')}
# Compte les appels. Avec plusieurs processus, un cache partagé est nécessaire : rediscache://…
CACHES = {'default': env.cache('CACHE_URL', default='locmemcache://')}

LANGUAGE_CODE = 'fr'
USE_TZ = True
TIME_ZONE = 'Africa/Douala'

CORS_ALLOWED_ORIGINS = env.list('CORS_ORIGINS', default=[])
CORS_ALLOW_HEADERS = ['authorization', 'content-type', 'x-kado-merchant', 'x-kado-client']
CORS_ALLOW_CREDENTIALS = True

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['accounts.authentication.KadoAuthentication'],
    # Fermé par défaut : une route oubliée n'est jamais publique.
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
    'DEFAULT_PARSER_CLASSES': ['rest_framework.parsers.JSONParser'],
    'DEFAULT_THROTTLE_CLASSES': ['rest_framework.throttling.UserRateThrottle', 'rest_framework.throttling.AnonRateThrottle'],
    'DEFAULT_THROTTLE_RATES': {'user': '100/min', 'anon': '20/min', 'session': '600/min', 'partner': '600/min'},
    # Nombre de relais devant Django : sans cela, un faux X-Forwarded-For contournerait les limites.
    'NUM_PROXIES': env.int('NUM_PROXIES', 1),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.LimitOffsetPagination',
    'PAGE_SIZE': 50,
    'EXCEPTION_HANDLER': 'common.errors.exception_handler',
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=15),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=30),
    'ISSUER': 'kado',
}
TEAM_SESSION_LIFETIME = timedelta(hours=12)  # équipe Kado

DATA_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
SECURE_CONTENT_TYPE_NOSNIFF = True
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SECURE_SSL_REDIRECT = env.bool('SSL_REDIRECT', True)
    SECURE_HSTS_SECONDS = 31_536_000

# Réglages métier
# Comptes d'essai en ligne, avec un code fixe. À retirer avant d'ouvrir Kado au public : ils se ferment au redémarrage.
COMPTES_ESSAI = env.bool('COMPTES_ESSAI', False)
SMS_BACKEND = env('SMS_BACKEND', default='accounts.sms.ConsoleSms' if DEBUG else 'accounts.sms.NotConfigured')
# Pour accounts.sms.HttpSms : tout se règle ici, sans écrire de code. Exemples dans .env.example
SMS_URL = env('SMS_URL', default='')
SMS_AUTHORIZATION = env('SMS_AUTHORIZATION', default='')
SMS_HEADERS = env('SMS_HEADERS', default='') or '{}'
SMS_BODY = env('SMS_BODY', default='') or '{"to": "{phone}", "message": "{text}"}'
SMS_FORMAT = env('SMS_FORMAT', default='') or 'json'
# E-mails de l'équipe Kado : smtp+tls://utilisateur:mot-de-passe@serveur:587
vars().update(env.email_url('EMAIL_URL', default='consolemail://'))
if not DEBUG and not env('EMAIL_URL', default=''):
    EMAIL_BACKEND = 'accounts.mail.NotConfigured'
EMAIL_TIMEOUT = 5  # le site abandonne au bout de 8 secondes
DEFAULT_FROM_EMAIL = env('EMAIL_FROM', default='') or 'Kado <ne-pas-repondre@localhost>'
# Notifications du site installé. Clé : python manage.py rappels --creer-cle
PUSH_PRIVATE_KEY = env('PUSH_PRIVATE_KEY', default='')
PUSH_CONTACT = env('PUSH_CONTACT', default='') or PUBLIC_URL  # adresse donnée aux navigateurs en cas de problème
TICKET_LIFETIME = timedelta(minutes=10)
REWARD_CODE_LIFETIME = timedelta(minutes=10)
OFFLINE_WINDOW = timedelta(hours=72)  # délai pour envoyer une vente faite sans réseau
