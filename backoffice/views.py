from django.db.models import Count
from rest_framework import serializers
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.views import CameroonPhoneField, TeamEmailField
from common.serializers import ReasonSerializer
from ledger.reversal import reverse
from ledger.views import TransactionListView, transactions
from merchants.models import Merchant
from offline.models import Device

from . import services
from .models import Alert, AuditLog
from .permissions import ROLES, require


def _valid(serializer_class, request):
    data = serializer_class(data=request.data)
    data.is_valid(raise_exception=True)
    return data.validated_data


def _page(request, rows, describe):
    pages = LimitOffsetPagination()
    return pages.get_paginated_response([describe(r) for r in pages.paginate_queryset(rows, request)])


class StatusSerializer(ReasonSerializer):
    status = serializers.ChoiceField(['ACTIVE', 'SUSPENDED', 'REJECTED', 'CLOSED'])


class PlanSerializer(ReasonSerializer):
    plan = serializers.ChoiceField(Merchant.Plan)


class ClientSearchSerializer(ReasonSerializer):
    phone = CameroonPhoneField()


class ClientStatusSerializer(ReasonSerializer):
    isActive = serializers.BooleanField()


class RoleSerializer(ReasonSerializer):
    phone = CameroonPhoneField()
    email = TeamEmailField(required=False)
    role = serializers.ChoiceField([*User.AdminRole, ''])  # vide : retirer l'accès


class OverviewView(APIView):
    def get(self, request):
        require(request.user, 'overview.read')
        return Response(services.overview())


class MerchantsView(APIView):
    def get(self, request):
        require(request.user, 'merchants.read')
        rows = Merchant.objects.prefetch_related('stores').annotate(clients=Count('cards', distinct=True), tills=Count('terminals', distinct=True)).order_by('-created_at')
        if status := request.query_params.get('status'):
            rows = rows.filter(status=status)
        if search := request.query_params.get('search'):
            rows = rows.filter(name__icontains=search)
        return _page(request, rows, lambda m: {
            'id': m.id, 'name': m.name, 'sector': m.sector, 'color': m.color, 'status': m.status, 'plan': m.plan, 'createdAt': m.created_at,
            'stores': [{'id': s.id, 'name': s.name} for s in m.stores.all()], 'clients': m.clients, 'tills': m.tills, 'address': next((s.address for s in m.stores.all()), '')})


class MerchantStatusView(APIView):
    def post(self, request, merchant_id):
        require(request.user, 'merchants.suspend')
        return Response(services.change_merchant_status(request.user, merchant_id, **_valid(StatusSerializer, request)))


class MerchantPlanView(APIView):
    def post(self, request, merchant_id):
        require(request.user, 'billing.manage')
        services.set_plan(request.user, merchant_id, **_valid(PlanSerializer, request))
        return Response(status=204)


class ClientSearchView(APIView):
    def post(self, request):  # POST : le numéro ne doit pas apparaître dans une adresse ni dans un journal web
        require(request.user, 'clients.assist')
        return Response(services.find_client(request.user, **_valid(ClientSearchSerializer, request)))


class ClientStatusView(APIView):
    def post(self, request, user_id):
        require(request.user, 'clients.assist')
        data = _valid(ClientStatusSerializer, request)
        services.set_client_active(request.user, user_id, data['isActive'], data['reason'])
        return Response(status=204)


class TransactionsView(TransactionListView):
    def get(self, request):
        require(request.user, 'operations.read')
        return self.paginated(request, transactions())


class ReverseTransactionView(APIView):
    def post(self, request, transaction_id):
        require(request.user, 'operations.correct')
        reverse(transaction_id, request.user, _valid(ReasonSerializer, request)['reason'])
        return Response(status=204)


class AlertsView(APIView):
    def get(self, request):
        require(request.user, 'fraud.manage')
        return _page(request, Alert.objects.select_related('merchant').order_by('resolved_at', '-created_at'), lambda a: {
            'id': a.id, 'kind': a.kind, 'merchant': a.merchant.name, 'details': a.details, 'createdAt': a.created_at, 'resolvedAt': a.resolved_at})


class ResolveAlertView(APIView):
    def post(self, request, alert_id):
        require(request.user, 'fraud.manage')
        services.resolve_alert(request.user, alert_id, _valid(ReasonSerializer, request)['reason'])
        return Response(status=204)


class DevicesView(APIView):
    def get(self, request):
        require(request.user, 'devices.manage')
        tills = Device.objects.filter(kind=Device.Kind.TERMINAL).select_related('merchant', 'store').order_by('-created_at')
        return _page(request, tills, lambda d: {'id': d.id, 'label': d.label, 'merchant': d.merchant.name, 'store': d.store and d.store.name,
                                                'lastSyncAt': d.last_sync_at, 'revokedAt': d.revoked_at})


class RevokeDeviceView(APIView):
    def post(self, request, device_id):
        # Un téléphone perdu se bloque aussi depuis l'assistance.
        kind = Device.objects.filter(pk=device_id).values_list('kind', flat=True).first()
        require(request.user, 'clients.assist' if kind == Device.Kind.PHONE else 'devices.manage')
        services.revoke_device(request.user, device_id, _valid(ReasonSerializer, request)['reason'])
        return Response(status=204)


class TeamView(APIView):
    def get(self, request):
        require(request.user, 'team.manage')
        return Response({'roles': {r: sorted(p) for r, p in ROLES.items()},
                         'members': [{'id': u.id, 'name': f'{u.first_name} {u.last_name}'.strip() or u.phone, 'phone': u.phone, 'email': u.email, 'role': u.admin_role}
                                     for u in User.objects.exclude(admin_role='').order_by('created_at')]})

    def post(self, request):
        require(request.user, 'team.manage')
        services.set_admin_role(request.user, **_valid(RoleSerializer, request))
        return Response(status=204)


class AuditView(APIView):
    def get(self, request):
        require(request.user, 'audit.read')
        rows = AuditLog.objects.order_by('-id')
        names = {u.id: f'{u.first_name} {u.last_name}'.strip() or 'Sans nom' for u in User.objects.exclude(admin_role='')}
        shops = dict(Merchant.objects.values_list('id', 'name'))
        return _page(request, rows, lambda a: {
            'id': a.id, 'action': a.action, 'by': names.get(a.actor_id, 'Client ou commerçant'), 'merchant': shops.get(a.merchant_id),
            'objectId': a.object_id, 'details': a.details, 'createdAt': a.created_at})
