from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from backoffice.permissions import require
from merchants.access import MANAGEMENT, current_staff

from .models import Event
from .services import for_merchant, for_team, record


class EventSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    kind = serializers.ChoiceField(Event.Kind)
    at = serializers.DateTimeField()
    merchantId = serializers.UUIDField(required=False, allow_null=True)


class BatchSerializer(serializers.Serializer):
    source = serializers.ChoiceField(Event.Source)
    events = serializers.ListField(child=EventSerializer(), min_length=1, max_length=100)


class MyActivityView(APIView):
    def post(self, request):
        data = BatchSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response({'accepted': record(request.user, data.validated_data['source'], data.validated_data['events'])})


class MerchantActivityView(APIView):
    def get(self, request):
        return Response(for_merchant(current_staff(request, MANAGEMENT).merchant))


class TeamActivityView(APIView):
    def get(self, request):
        require(request.user, 'overview.read')
        return Response(for_team())
