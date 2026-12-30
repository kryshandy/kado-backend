from django.db import transaction
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.views import CameroonPhoneField
from common.errors import KadoError

from .access import CASH_DESK, MANAGEMENT, current_staff
from .models import MAX_SALE, Merchant, Staff, Store
from .services import add_staff, create_merchant, statistics, update_staff


class MerchantSerializer(serializers.Serializer):
    name = serializers.CharField(min_length=2, max_length=100)
    sector = serializers.ChoiceField(['supermarché', 'coiffure', 'restaurant', 'pharmacie', 'boissons', 'boutique', 'autre'])
    address = serializers.CharField(max_length=200, required=False, default='')
    color = serializers.RegexField(r'^#[0-9A-Fa-f]{6}$', default='#016146')


class StoreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Store
        fields = ['id', 'name', 'address', 'latitude', 'longitude', 'phone', 'hours']
        extra_kwargs = {'latitude': {'coerce_to_string': False}, 'longitude': {'coerce_to_string': False}}

    def validate_phone(self, value):
        # Le même format que les comptes : le bouton « Appeler » marche partout.
        return CameroonPhoneField().run_validation(value) if value.strip() else ''

    def validate(self, data):
        if not {'latitude', 'longitude'} & data.keys():
            return data
        latitude, longitude = data.get('latitude'), data.get('longitude')
        if (latitude is None) != (longitude is None):
            raise serializers.ValidationError('Donnez la latitude et la longitude ensemble')
        # Limites du Cameroun : attrape aussi les deux nombres inversés, l'erreur la plus courante.
        if latitude is not None and not (1.6 <= latitude <= 13.1 and 8.4 <= longitude <= 16.2):
            raise serializers.ValidationError('Cette position n’est pas au Cameroun. Vérifiez l’ordre : latitude, puis longitude')
        return data


class StaffSerializer(serializers.Serializer):
    phone = CameroonPhoneField()
    firstName = serializers.CharField(source='first_name', max_length=60)
    role = serializers.ChoiceField(Staff.Role)
    storeId = serializers.PrimaryKeyRelatedField(source='store', queryset=Store.objects.none(), required=False)

    def __init__(self, *args, merchant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['storeId'].queryset = merchant.stores.all()  # jamais le magasin d'un autre


class StaffChangeSerializer(serializers.Serializer):
    role = serializers.ChoiceField(Staff.Role, required=False)
    isActive = serializers.BooleanField(source='is_active', required=False)
    maxAmount = serializers.IntegerField(source='max_amount', min_value=0, max_value=10_000_000, required=False)
    dailyPointsCap = serializers.IntegerField(source='daily_points_cap', min_value=0, max_value=1_000_000, required=False)


def _valid(serializer):
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class ShopsView(APIView):
    """Annuaire public : seulement ce qu'un passant pourrait lire sur la vitrine."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, _request):
        shops = Merchant.objects.filter(status=Merchant.Status.ACTIVE).prefetch_related('stores', 'programs__versions').order_by('name')
        return Response([{
            'id': m.id, 'name': m.name, 'sector': m.sector, 'color': m.color,
            'offers': [v.display_text for v in rules],
            # Le premier cadeau de chaque règle, pour le montrer sans relire toute la phrase.
            'gifts': [v.definition['tiers'][0]['reward']['label'] for v in rules],
            'stores': StoreSerializer(m.stores.all(), many=True).data,
        } for m in shops for rules in [[max(p.versions.all(), key=lambda v: v.number) for p in m.programs.all() if p.status == 'ACTIVE']]])


class CreateMerchantView(APIView):
    def post(self, request):
        merchant = create_merchant(request.user, **_valid(MerchantSerializer(data=request.data)))
        return Response({'id': merchant.id, 'status': merchant.status}, status=201)


class MyMerchantView(APIView):
    def get(self, request):
        m = current_staff(request, CASH_DESK).merchant
        return Response({'id': m.id, 'name': m.name, 'sector': m.sector, 'color': m.color, 'status': m.status, 'plan': m.plan})

    def patch(self, request):
        merchant = current_staff(request, [Staff.Role.OWNER]).merchant
        changes = _valid(MerchantSerializer(data=request.data, partial=True))
        changes.pop('address', None)
        for field, value in changes.items():
            setattr(merchant, field, value)
        merchant.save()
        return self.get(request)


class StatisticsView(APIView):
    def get(self, request):
        return Response(statistics(current_staff(request, MANAGEMENT).merchant))


class StoresView(APIView):
    def get(self, request):
        return Response(StoreSerializer(current_staff(request, CASH_DESK).merchant.stores.order_by('name'), many=True).data)

    def post(self, request):
        staff = current_staff(request, [Staff.Role.OWNER])
        data = StoreSerializer(data=request.data)
        _valid(data)
        with transaction.atomic():
            merchant = Merchant.objects.select_for_update().get(pk=staff.merchant_id)
            if merchant.plan != Merchant.Plan.BUSINESS and merchant.stores.exists():
                raise KadoError('PLAN_LIMIT')
            data.save(merchant=merchant)
        return Response(data.data, status=201)


class StoreView(APIView):
    def patch(self, request, store_id):
        store = current_staff(request, [Staff.Role.OWNER]).merchant.stores.filter(pk=store_id).first()
        if store is None:
            raise KadoError('NOT_FOUND')
        data = StoreSerializer(store, data=request.data, partial=True)
        _valid(data)
        data.save()
        return Response(data.data)


def describe_staff(s):
    return {'id': s.id, 'name': f'{s.user.first_name} {s.user.last_name}'.strip() or s.user.phone, 'phone': s.user.phone, 'role': s.role, 'code': s.code,
            'store': s.store and s.store.name, 'isActive': s.is_active, 'maxAmount': s.max_amount, 'dailyPointsCap': s.daily_points_cap}


class TeamView(APIView):
    def get(self, request):
        team = current_staff(request, MANAGEMENT).merchant.staff.select_related('user', 'store').order_by('-is_active', 'code')
        return Response([describe_staff(s) for s in team])

    def post(self, request):
        boss = current_staff(request, MANAGEMENT)
        return Response(describe_staff(add_staff(boss, **_valid(StaffSerializer(data=request.data, merchant=boss.merchant)))), status=201)


class TeamMemberView(APIView):
    def patch(self, request, staff_id):
        boss = current_staff(request, MANAGEMENT)
        return Response(describe_staff(update_staff(boss, staff_id, dict(_valid(StaffChangeSerializer(data=request.data))))))
