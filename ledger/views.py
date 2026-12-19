from django.utils import timezone
from rest_framework import serializers
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.views import ProfileSerializer
from common.errors import KadoError
from common.serializers import ReasonSerializer
from merchants.access import CASH_DESK, CORRECTION, current_staff
from merchants.models import Merchant
from sharing.models import ConsentEvent

from . import rewards
from .credit import credit_from_token, get_or_create_card
from .models import Reward, Transaction
from .reversal import reverse
from .tickets import create_ticket


class AmountSerializer(serializers.Serializer):
    amount = serializers.IntegerField(min_value=1, max_value=10_000_000)


class TokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=1024)


class MerchantIdSerializer(serializers.Serializer):
    merchantId = serializers.UUIDField()


def validated(serializer_class, request):
    data = serializer_class(data=request.data)
    data.is_valid(raise_exception=True)
    return data.validated_data


class TicketView(APIView):
    def post(self, request):
        staff = current_staff(request, CASH_DESK)
        return Response(create_ticket(staff, validated(AmountSerializer, request)['amount']), status=201)


class ScanView(APIView):
    def post(self, request):
        return Response(credit_from_token(validated(TokenSerializer, request)['token'], request.user))


class ReserveRewardView(APIView):
    def post(self, request):
        staff = current_staff(request, CASH_DESK)
        return Response(rewards.reserve(staff.merchant_id, validated(TokenSerializer, request)['token'], staff))


class DeliverRewardView(APIView):
    def post(self, request, reward_id):
        return Response(rewards.deliver(current_staff(request, CASH_DESK).merchant_id, request.user, reward_id))


class ShowRewardView(APIView):
    def post(self, request, reward_id):
        return Response(rewards.show(request.user, reward_id))


class ConfirmRewardView(APIView):
    def post(self, request, reward_id):
        return Response(rewards.confirm(request.user, reward_id))


class MyCardsView(APIView):
    def get(self, request):
        cards = request.user.cards.select_related('merchant').prefetch_related('rewards', 'counters__program__versions').order_by('created_at')
        return Response([self.describe(card) for card in cards])

    def describe(self, card):
        programs = []
        for counter in card.counters.all():
            version = max(counter.program.versions.all(), key=lambda v: v.number)
            tiers = version.definition['tiers']
            programs.append({
                'name': version.definition['name'], 'unit': version.definition['counter']['type'], 'text': version.display_text,
                'value': counter.value, 'next': next((t['threshold'] for t in tiers if t['threshold'] > counter.value), tiers[-1]['threshold']),
            })
        return {
            'merchant': {'id': card.merchant_id, 'name': card.merchant.name, 'sector': card.merchant.sector, 'color': card.merchant.color},
            'clientNumber': card.client_number,
            'programs': programs,
            'rewards': [{'id': r.id, 'label': r.details['label'], 'expiresAt': r.expires_at, 'status': r.status}
                        for r in card.rewards.all() if r.status in (Reward.Status.AVAILABLE, Reward.Status.RESERVED) and r.expires_at > timezone.now()],
        }

    def post(self, request):
        """Ajouter une carte depuis l'annuaire, avant même le premier achat."""
        merchant = Merchant.objects.filter(pk=validated(MerchantIdSerializer, request)['merchantId'], status=Merchant.Status.ACTIVE).first()
        if merchant is None:
            raise KadoError('NOT_FOUND')
        get_or_create_card(request.user, merchant.id)
        return Response(status=204)


def describe_transaction(tx):
    return {'id': tx.id, 'kind': tx.kind, 'amount': tx.amount, 'occurredAt': tx.occurred_at, 'offline': bool(tx.ticket and tx.ticket.device_id),
            'receipt': tx.ticket.receipt_number if tx.ticket else '', 'gains': [{'value': e.gained, 'unit': e.version.definition['counter']['type']} for e in tx.entries.all()], 'reason': tx.reason,
            'reversed': hasattr(tx, 'reversal'), 'merchant': tx.card.merchant.name, 'merchantId': tx.card.merchant_id, 'clientNumber': tx.card.client_number,
            'cashier': tx.staff.code if tx.staff else None}


def transactions(**filters):
    return (Transaction.objects.filter(**filters).select_related('card__merchant', 'ticket', 'staff', 'reversal')
            .prefetch_related('entries__version').order_by('-created_at'))


class TransactionListView(APIView):
    def paginated(self, request, rows):
        pages = LimitOffsetPagination()
        return pages.get_paginated_response([describe_transaction(t) for t in pages.paginate_queryset(rows, request)])


class MyHistoryView(TransactionListView):
    def get(self, request):
        shop = request.query_params.get('merchant')
        return self.paginated(request, transactions(card__client=request.user, **({'card__merchant_id': shop} if shop else {})))


class ExportView(APIView):
    """Toutes les données d'un client, dans un fichier lisible : un droit prévu par la loi."""

    def get(self, request):
        user = request.user
        return Response({
            'profil': ProfileSerializer(user).data,
            'cartes': [MyCardsView().describe(c) for c in user.cards.all()],
            'achats': [describe_transaction(t) for t in transactions(card__client=user)],
            'partages': list(ConsentEvent.objects.filter(client_id=user.id).order_by('id').values('merchant_id', 'scope', 'granted', 'created_at')),
            'appareils': list(user.device_set.values('label', 'created_at', 'revoked_at')),
        })


class ShopTransactionsView(TransactionListView):
    def get(self, request):
        return self.paginated(request, transactions(card__merchant=current_staff(request, CORRECTION).merchant))


class ReverseView(APIView):
    def post(self, request, transaction_id):
        staff = current_staff(request, CORRECTION)
        reverse(transaction_id, request.user, validated(ReasonSerializer, request)['reason'], staff.merchant_id)
        return Response(status=204)
