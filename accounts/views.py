from django.conf import settings
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView

from common.errors import KadoError
from merchants.models import MAX_SALE

from .models import User
from .services import delete_account, login_team, login_with_code, send_login_code, send_team_code

COOKIE = 'kado_refresh'


class CameroonPhoneField(serializers.RegexField):
    """Accepte « 6 91 23 45 67 » et renvoie +237691234567."""

    def __init__(self, **kwargs):
        super().__init__(r'^\+2376\d{8}$', error_messages={'invalid': 'Écrivez un numéro à 9 chiffres qui commence par 6.'}, **kwargs)

    def to_internal_value(self, data):
        digits = ''.join(c for c in str(data) if c.isdigit())
        return super().to_internal_value('+' + (digits if digits.startswith('237') else f'237{digits}'))


class PhoneSerializer(serializers.Serializer):
    phone = CameroonPhoneField()


class CodeSerializer(PhoneSerializer):
    code = serializers.RegexField(r'^\d{6}$', error_messages={'invalid': 'Le code a 6 chiffres.'})


class TeamEmailField(serializers.EmailField):
    """Une adresse n'a qu'une écriture : sans majuscules ni espaces autour."""

    def to_internal_value(self, data):
        return super().to_internal_value(str(data).lower())


class TeamEmailSerializer(serializers.Serializer):
    email = TeamEmailField()


class TeamCodeSerializer(TeamEmailSerializer):
    code = serializers.RegexField(r'^\d{6}$', error_messages={'invalid': 'Le code a 6 chiffres.'})


def _session(request, tokens, lifetime):
    response = Response(tokens)
    if request.headers.get('X-Kado-Client') == 'web':
        # Dans un navigateur, le jeton long n'est jamais lisible par JavaScript.
        response.set_cookie(COOKIE, response.data.pop('refresh'), max_age=lifetime, path='/api/v1/auth',
                            httponly=True, secure=not settings.DEBUG, samesite='Strict')
    return response


class SendCodeView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        data = PhoneSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        send_login_code(data.validated_data['phone'])
        # Même réponse que le compte existe ou non.
        return Response(status=204)


class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        data = CodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return _session(request, login_with_code(**data.validated_data), settings.SIMPLE_JWT['REFRESH_TOKEN_LIFETIME'])


class SendTeamCodeView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        data = TeamEmailSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        send_team_code(data.validated_data['email'])
        # Même réponse que l'adresse soit connue ou non.
        return Response(status=204)


class TeamLoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        data = TeamCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return _session(request, login_team(**data.validated_data), settings.TEAM_SESSION_LIFETIME)


class SessionThrottle(AnonRateThrottle):
    """Beaucoup de téléphones partagent l'adresse de leur opérateur. Ces jetons signés ne se devinent pas : la limite peut être large."""

    scope = 'session'


class _CookieMixin:
    """Le web envoie son jeton par cookie, les mobiles dans le corps de la requête."""

    throttle_classes = [SessionThrottle]

    def get_serializer(self, *args, **kwargs):
        data = kwargs.get('data')
        if data is not None and 'refresh' not in data:
            if not self.request.COOKIES.get(COOKIE):
                raise KadoError('UNAUTHENTICATED')
            kwargs['data'] = {'refresh': self.request.COOKIES[COOKIE]}
        return super().get_serializer(*args, **kwargs)


class RefreshView(_CookieMixin, TokenRefreshView):
    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except User.DoesNotExist as exc:
            raise KadoError('UNAUTHENTICATED') from exc


class LogoutView(_CookieMixin, TokenBlacklistView):
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        response.delete_cookie(COOKIE, path='/api/v1/auth', samesite='Strict')
        return response


class ProfileSerializer(serializers.ModelSerializer):
    firstName = serializers.CharField(source='first_name', max_length=60, required=False, allow_blank=True)
    lastName = serializers.CharField(source='last_name', max_length=60, required=False, allow_blank=True)
    birthDate = serializers.DateField(source='birth_date', required=False, allow_null=True)

    def validate_birthDate(self, value):
        if value and not (1900 <= value.year and value <= timezone.localdate()):
            raise serializers.ValidationError('Vérifiez l’année de naissance.')
        return value

    class Meta:
        model = User
        fields = ['id', 'phone', 'firstName', 'lastName', 'birthDate', 'sex']
        read_only_fields = ['id', 'phone']


class MeView(APIView):
    def get(self, request):
        jobs = request.user.jobs.filter(is_active=True).select_related('merchant', 'store').order_by('merchant__name')
        return Response({
            **ProfileSerializer(request.user).data,
            'adminRole': request.user.admin_role if request.user.in_team_session else None,
            'jobs': [{'merchantId': j.merchant_id, 'merchant': j.merchant.name, 'color': j.merchant.color, 'status': j.merchant.status,
                      'store': j.store and j.store.name, 'role': j.role, 'code': j.code, 'maxAmount': MAX_SALE if j.role == 'OWNER' else j.max_amount} for j in jobs],
        })

    def delete(self, request):
        delete_account(request.user)
        return Response(status=204)

    def patch(self, request):
        data = ProfileSerializer(request.user, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)
