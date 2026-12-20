from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from backoffice.services import revoke_device
from common.errors import KadoError
from common.serializers import ReasonSerializer
from common.tokens import b64encode, device_encryption_key, load_public_key
from merchants.access import CASH_DESK, MANAGEMENT, current_staff

from .models import Device
from .sync import credit_client, sync_sales


class DeviceSerializer(serializers.Serializer):
    publicKey = serializers.CharField(max_length=90)
    label = serializers.CharField(min_length=2, max_length=60)
    storeId = serializers.UUIDField(required=False)  # caisses seulement

    def validate_publicKey(self, value):
        try:
            load_public_key(value)
        except ValueError as exc:
            raise serializers.ValidationError('Clé publique P-256 attendue') from exc
        return value


class SaleSerializer(serializers.Serializer):
    sale = serializers.CharField(max_length=1024)
    client = serializers.CharField(max_length=1024, required=False)


class CreditClientSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    amount = serializers.IntegerField(min_value=1, max_value=10_000_000)
    client = serializers.CharField(max_length=1024)


class SyncSerializer(serializers.Serializer):
    sales = SaleSerializer(many=True, allow_empty=False, max_length=50)


def register_device(request, **owner):
    data = DeviceSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    if 'merchant' in owner and 'storeId' in data.validated_data:
        store = owner['merchant'].stores.filter(pk=data.validated_data['storeId']).first()
        if store is None:
            raise KadoError('NOT_FOUND')
        owner['store_id'] = store.id
    device = Device.objects.create(public_key=data.validated_data['publicKey'], label=data.validated_data['label'], **owner)
    # Donnée une seule fois, sur une liaison chiffrée. Elle cache le contenu des QR ; la signature, elle, reste propre à l'appareil.
    return Response({'deviceId': device.id, 'encryptionKey': b64encode(device_encryption_key(device.id))}, status=201)


class MyDevicesView(APIView):
    def get(self, request):
        return Response([{'id': d.id, 'label': d.label, 'createdAt': d.created_at, 'revokedAt': d.revoked_at}
                         for d in request.user.device_set.order_by('-created_at')])

    def post(self, request):
        return register_device(request, kind=Device.Kind.PHONE, owner=request.user)


class RevokeMyDeviceView(APIView):
    def post(self, request, device_id):
        revoke_device(request.user, device_id, 'Bloqué par son propriétaire', owner=request.user)
        return Response(status=204)


class TerminalsView(APIView):
    def get(self, request):
        staff = current_staff(request, MANAGEMENT)
        return Response([{'id': d.id, 'label': d.label, 'store': d.store and d.store.name, 'lastSyncAt': d.last_sync_at, 'revokedAt': d.revoked_at}
                         for d in staff.merchant.terminals.select_related('store').order_by('label')])

    def post(self, request):
        staff = current_staff(request, MANAGEMENT)
        return register_device(request, kind=Device.Kind.TERMINAL, merchant=staff.merchant, store_id=staff.store_id)


class RevokeTerminalView(APIView):
    def post(self, request, device_id):
        staff = current_staff(request, MANAGEMENT)
        data = ReasonSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        revoke_device(request.user, device_id, data.validated_data['reason'], merchant_id=staff.merchant_id)
        return Response(status=204)


class CreditClientView(APIView):
    def post(self, request):
        staff = current_staff(request, CASH_DESK)
        data = CreditClientSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        sale = data.validated_data
        return Response(credit_client(staff, sale['id'], sale['amount'], sale['client']))


class SyncView(APIView):
    def post(self, request):
        staff = current_staff(request, CASH_DESK)
        data = SyncSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response({'results': sync_sales(staff.merchant_id, data.validated_data['sales'])})
