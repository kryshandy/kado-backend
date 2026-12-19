from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.throttling import UserRateThrottle

from .models import ApiKey, digest


class ApiKeyAuthentication(BaseAuthentication):
    def authenticate(self, request):
        kind, _, secret = get_authorization_header(request).decode('latin-1').partition(' ')
        if kind.lower() != 'bearer':
            return None
        key = ApiKey.objects.select_related('merchant').filter(digest=digest(secret.strip()), revoked_at=None).first()
        if key is None:
            raise AuthenticationFailed
        ApiKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now())
        return key, key

    def authenticate_header(self, _request):
        return 'Bearer'


class PartnerThrottle(UserRateThrottle):
    scope = 'partner'
