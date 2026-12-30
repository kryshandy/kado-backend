import re

from django.db.models import F, Sum
from django.utils import timezone
from rest_framework import serializers
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from backoffice.models import AuditLog
from backoffice.permissions import require
from common.errors import KadoError
from common.serializers import ReasonSerializer
from ledger import rewards
from ledger.views import validated
from merchants.access import MANAGEMENT, current_staff
from merchants.models import MAX_SALE, Merchant, Staff, Store
from offline.sync import sync_sales
from offline.views import SyncSerializer, register_device

from . import services
from .auth import ApiKeyAuthentication, PartnerThrottle
from .models import ApiKey, Sale


class MoneyField(serializers.IntegerField):
    """Accepte 16300, « 16300.00 » ou « 16 300,00 » : chaque logiciel a son format."""

    def to_internal_value(self, data):
        if isinstance(data, (str, float)):
            data = re.sub(r'\s', '', str(data))
            data = re.sub(r'[.,]0{1,2}$', '', data)
        return super().to_internal_value(data)


class ReferenceField(serializers.RegexField):
    """Le numéro de ticket sert aussi dans les adresses : lettres, chiffres, point, tiret, souligné."""

    def __init__(self, **kwargs):
        super().__init__(r'^[A-Z0-9._-]{1,64}$', **kwargs)

    def to_internal_value(self, data):
        return super().to_internal_value(str(data).strip().upper())


class SaleSerializer(serializers.Serializer):
    reference = ReferenceField()
    amount = MoneyField(min_value=1, max_value=100_000_000)
    occurredAt = serializers.DateTimeField(source='occurred_at', required=False)  # sans fuseau : heure du Cameroun
    clientCode = serializers.CharField(source='client_code', max_length=1024, required=False)


class ImportSerializer(serializers.Serializer):
    sales = SaleSerializer(many=True, allow_empty=False, max_length=500)


class StoreImportSerializer(serializers.Serializer):
    storeId = serializers.UUIDField()
    sales = serializers.ListField(child=serializers.DictField(), allow_empty=False, max_length=500)


def _import_by_hand(store, max_amount, rows):
    """Un fichier a toujours une ligne étrange : elle est refusée seule, avec sa raison, et les autres passent."""
    results, good = [None] * len(rows), []
    for i, row in enumerate(rows):
        sale = SaleSerializer(data=row)
        if sale.is_valid():
            good.append((i, sale.validated_data))
        else:
            wrong = next((FIELDS[f] for f in FIELDS if f in sale.errors), 'ligne illisible')
            results[i] = {'reference': str(row.get('reference', ''))[:64], 'status': 'REJECTED', 'code': 'INVALID_INPUT', 'message': f'À corriger : {wrong}.'}
    for (i, _), result in zip(good, services.import_sales(store, max_amount, [sale for _, sale in good])):
        results[i] = result
    return results


FIELDS = {'reference': 'numéro de ticket', 'amount': 'montant', 'occurredAt': 'date', 'clientCode': 'code du client'}


class RefundSerializer(serializers.Serializer):
    refundReference = ReferenceField(source='refund_reference')
    amount = MoneyField(min_value=1, max_value=100_000_000, required=False)
    reason = serializers.CharField(max_length=200, required=False, default='Retour en caisse')


class ClientCodeSerializer(serializers.Serializer):
    clientCode = serializers.CharField(max_length=1024)


class RewardCodeSerializer(serializers.Serializer):
    rewardCode = serializers.CharField(max_length=1024)


class ReceiptSerializer(serializers.Serializer):
    storeId = serializers.UUIDField()
    reference = ReferenceField()
    amount = MoneyField(min_value=1, max_value=100_000_000)


class KeySerializer(serializers.Serializer):
    storeId = serializers.UUIDField()
    label = serializers.CharField(min_length=2, max_length=60)


# --- Pour les logiciels de caisse et les ERP ------------------------------


class PartnerView(APIView):
    authentication_classes = [ApiKeyAuthentication]
    throttle_classes = [PartnerThrottle]


class StatusView(PartnerView):
    def get(self, request):
        key = request.user
        return Response({'merchant': key.merchant.name, 'store': key.store.name, 'active': key.merchant.status == Merchant.Status.ACTIVE, 'serverTime': timezone.now()})


class SalesView(PartnerView):
    def get(self, request):
        """Rapprochement de fin de journée : ce que Kado a reçu ce jour-là."""
        day = serializers.DateField().run_validation(request.query_params.get('date') or timezone.localdate().isoformat())
        rows = Sale.objects.filter(store=request.user.store_id, occurred_at__date=day).select_related('ticket').order_by('occurred_at')
        totals = rows.aggregate(amount=Sum('amount'), refunded=Sum('refunded'))
        pages = LimitOffsetPagination()
        page = pages.paginate_queryset(rows, request)
        return Response({'date': day, 'count': pages.count, 'totalAmount': totals['amount'] or 0, 'totalRefunded': totals['refunded'] or 0,
                         'sales': [{'reference': s.reference, 'amount': s.amount, 'refunded': s.refunded, 'credited': bool(s.ticket.used_at)} for s in page]})

    def post(self, request):
        key = request.user
        return Response(services.record_sale(key.store, key.max_amount, **validated(SaleSerializer, request)), status=201)


class ImportView(PartnerView):
    def post(self, request):
        key = request.user
        return Response({'results': services.import_sales(key.store, key.max_amount, validated(ImportSerializer, request)['sales'])})


class SaleView(PartnerView):
    def get(self, request, reference):
        sale = Sale.objects.select_related('ticket').filter(store=request.user.store_id, reference=reference.upper()).first()
        if sale is None:
            raise KadoError('NOT_FOUND')
        return Response(services.describe_sale(sale))


class RefundView(PartnerView):
    def post(self, request, reference):
        return Response(services.refund_sale(request.user.store, request.user, reference.upper(), **validated(RefundSerializer, request)))


class ClientView(PartnerView):
    def post(self, request):
        return Response(services.look_up_client(request.user.merchant_id, validated(ClientCodeSerializer, request)['clientCode']))


class RedeemView(PartnerView):
    def post(self, request):
        return Response(rewards.reserve(request.user.merchant_id, validated(RewardCodeSerializer, request)['rewardCode']))


class DeliverView(PartnerView):
    def post(self, request, reward_id):
        return Response(rewards.deliver(request.user.merchant_id, request.user, reward_id))


class TerminalView(PartnerView):
    """Une caisse qui signe elle-même ses tickets continue pendant une coupure."""

    def post(self, request):
        key = request.user
        return register_device(request, kind='TERMINAL', merchant=key.merchant, store_id=key.store_id, max_amount=key.max_amount)


class SignedSalesView(PartnerView):
    def post(self, request):
        return Response({'results': sync_sales(request.user.merchant_id, validated(SyncSerializer, request)['sales'])})


# --- Gestion des clés et import manuel ------------------------------------


def describe_key(k):
    return {'id': k.id, 'label': k.label, 'prefix': k.prefix, 'merchant': k.merchant.name, 'store': k.store.name,
            'createdAt': k.created_at, 'lastUsedAt': k.last_used_at, 'revokedAt': k.revoked_at}


def _create_key(request, stores):
    data = validated(KeySerializer, request)
    store = stores.filter(pk=data['storeId']).first()
    if store is None:
        raise KadoError('NOT_FOUND')
    key, secret = services.create_key(request.user, store, data['label'])
    return Response({**describe_key(key), 'secret': secret}, status=201)


def _keys(**filters):
    return ApiKey.objects.filter(**filters).select_related('merchant', 'store').order_by(F('revoked_at').desc(nulls_first=True), '-created_at')


class MerchantKeysView(APIView):
    def get(self, request):
        return Response([describe_key(k) for k in _keys(merchant=current_staff(request, MANAGEMENT).merchant)])

    def post(self, request):
        merchant = current_staff(request, [Staff.Role.OWNER]).merchant
        if merchant.plan != Merchant.Plan.BUSINESS:
            raise KadoError('PLAN_LIMIT')
        return _create_key(request, merchant.stores)


class RevokeMerchantKeyView(APIView):
    def post(self, request, key_id):
        staff = current_staff(request, [Staff.Role.OWNER])
        services.revoke_key(request.user, key_id, validated(ReasonSerializer, request)['reason'], merchant_id=staff.merchant_id)
        return Response(status=204)


class MerchantImportView(APIView):
    """Fichier exporté d'un logiciel fermé, envoyé à la main par un responsable."""

    def post(self, request):
        staff = current_staff(request, MANAGEMENT)
        if staff.merchant.plan != Merchant.Plan.BUSINESS:
            raise KadoError('PLAN_LIMIT')
        data = validated(StoreImportSerializer, request)
        store = staff.merchant.stores.filter(pk=data['storeId']).first()
        if store is None:
            raise KadoError('NOT_FOUND')
        results = _import_by_hand(store, MAX_SALE if staff.role == Staff.Role.OWNER else staff.max_amount, data['sales'])
        AuditLog.objects.create(actor_id=request.user.id, merchant_id=staff.merchant_id, action='SALES_IMPORTED', object_id=str(store.id), details={'lignes': len(results)})
        return Response({'results': results})


class AdminKeysView(APIView):
    def get(self, request):
        require(request.user, 'api.manage')
        return Response([describe_key(k) for k in _keys()])

    def post(self, request):
        require(request.user, 'api.manage')
        return _create_key(request, Store.objects.all())


class RevokeAdminKeyView(APIView):
    def post(self, request, key_id):
        require(request.user, 'api.manage')
        services.revoke_key(request.user, key_id, validated(ReasonSerializer, request)['reason'])
        return Response(status=204)


class MyReceiptsView(APIView):
    def post(self, request):
        data = validated(ReceiptSerializer, request)
        store = Store.objects.filter(pk=data.pop('storeId'), merchant__status=Merchant.Status.ACTIVE).first()
        if store is None:
            raise KadoError('NOT_FOUND')
        return Response(services.claim_receipt(request.user, store, **data))
