from django.db import transaction
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from common.errors import KadoError
from merchants.access import CASH_DESK, current_staff
from merchants.models import Merchant, Staff

from .definition import DefinitionSerializer
from .engine import publish
from .models import Program
from .rules import display_text, simulate


class PreviewSerializer(serializers.Serializer):
    definition = DefinitionSerializer()
    amounts = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=10_000_000), min_length=1, max_length=20)


class StatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(['ACTIVE', 'PAUSED', 'ENDED'])


class PreviewView(APIView):
    def post(self, request):
        current_staff(request, [Staff.Role.OWNER])
        data = PreviewSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return Response(simulate(**data.validated_data))


def describe(program):
    version = max(program.versions.all(), key=lambda v: v.number)
    return {'id': program.id, 'status': program.status, 'version': version.number, 'text': version.display_text,
            'publishedAt': version.published_at, 'definition': version.definition}


def publish_request(request, program):
    data = DefinitionSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    publish(program, data.validated_data, display_text(data.validated_data), request.user)
    return describe(program)


class ProgramsView(APIView):
    def get(self, request):
        programs = current_staff(request, CASH_DESK).merchant.programs.exclude(status=Program.Status.ENDED).prefetch_related('versions')
        return Response([describe(p) for p in programs])

    @transaction.atomic
    def post(self, request):
        staff = current_staff(request, [Staff.Role.OWNER])
        merchant = Merchant.objects.select_for_update().get(pk=staff.merchant_id)
        if merchant.plan == Merchant.Plan.FREE and merchant.programs.exclude(status=Program.Status.ENDED).exists():
            raise KadoError('PLAN_LIMIT')
        return Response(publish_request(request, Program.objects.create(merchant=merchant)), status=201)


class ProgramView(APIView):
    def _program(self, request, program_id):
        program = Program.objects.select_for_update().filter(pk=program_id, merchant=current_staff(request, [Staff.Role.OWNER]).merchant).first()
        if program is None or program.status == Program.Status.ENDED:
            raise KadoError('NOT_FOUND')
        return program

    @transaction.atomic
    def put(self, request, program_id):
        """Publie une nouvelle version. Les achats déjà faits gardent l'ancienne règle."""
        return Response(publish_request(request, self._program(request, program_id)))

    @transaction.atomic
    def patch(self, request, program_id):
        data = StatusSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        program = self._program(request, program_id)
        program.status = data.validated_data['status']
        program.save(update_fields=['status'])
        return Response(describe(program))
