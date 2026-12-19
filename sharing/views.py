from rest_framework import serializers
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from merchants.access import MANAGEMENT, current_staff

from .models import Scope
from .services import describe_clients, get_sharing, shop_clients, update_sharing


class SharingView(APIView):
    def get(self, request, merchant_id):
        return Response(get_sharing(request.user, merchant_id))

    def patch(self, request, merchant_id):
        changes = request.data
        if not isinstance(changes, dict) or not changes or any(k not in Scope.values or not isinstance(v, bool) for k, v in changes.items()):
            raise serializers.ValidationError('Informations attendues : ' + ', '.join(Scope.values))
        return Response(update_sharing(request.user, merchant_id, changes))


class ShopClientsView(APIView):
    def get(self, request):
        staff = current_staff(request, MANAGEMENT)
        pages = LimitOffsetPagination()
        cards = pages.paginate_queryset(shop_clients(staff.merchant_id), request)
        return pages.get_paginated_response(describe_clients(cards, staff.merchant_id))
