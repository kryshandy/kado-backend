from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from activity.services import forget
from common.tokens import b64decode, load_public_key
from sharing.services import allow_all_notifications

from .models import PushSubscription, ReminderSettings
from .push import is_push_service, public_key
from .rules import EARLIEST, LATEST
from .services import as_rules, next_reminder, settings_of

MAX_BROWSERS = 10


class ReminderSerializer(serializers.ModelSerializer):
    time = serializers.TimeField(format='%H:%M', required=False)
    weekday = serializers.IntegerField(min_value=1, max_value=7, required=False)
    allShops = serializers.BooleanField(required=False, write_only=True)

    class Meta:
        model = ReminderSettings
        fields = ['enabled', 'frequency', 'weekday', 'time', 'gifts', 'nearby', 'activity', 'allShops']

    def validate_time(self, value):
        if not EARLIEST <= value <= LATEST:
            raise serializers.ValidationError('Choisissez une heure entre 08:00 et 20:00')
        return value.replace(second=0, microsecond=0)


class RemindersView(APIView):
    def get(self, request):
        prefs = settings_of(request.user)
        return Response({**as_rules(prefs), 'pushKey': public_key(), 'next': next_reminder(request.user, prefs)})

    def patch(self, request):
        data = ReminderSerializer(settings_of(request.user), data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        all_shops = data.validated_data.pop('allShops', None)
        data.save()
        if data.validated_data.get('activity') is False:
            forget(request.user)  # accord retiré : l'activité gardée est effacée tout de suite
        if all_shops is not None:
            allow_all_notifications(request.user, all_shops)
        return self.get(request)


class SubscriptionSerializer(serializers.Serializer):
    endpoint = serializers.URLField(max_length=500)
    p256dh = serializers.CharField(max_length=90)
    auth = serializers.CharField(max_length=30)

    def validate_endpoint(self, value):
        if not is_push_service(value):
            raise serializers.ValidationError('Service de notification inconnu')
        return value

    def validate(self, data):
        try:
            load_public_key(data['p256dh'])
            valid = len(b64decode(data['auth'])) == 16
        except ValueError:
            valid = False
        if not valid:
            raise serializers.ValidationError('Clés du navigateur incorrectes')
        return data


class EndpointSerializer(serializers.Serializer):
    endpoint = serializers.URLField(max_length=500)


class SubscriptionsView(APIView):
    def post(self, request):
        data = SubscriptionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        others = PushSubscription.objects.filter(user=request.user).exclude(endpoint=data.validated_data['endpoint'])
        if others.count() >= MAX_BROWSERS:
            others.order_by('created_at').first().delete()
        # Même navigateur, autre compte : les rappels suivent la personne connectée.
        PushSubscription.objects.update_or_create(endpoint=data.validated_data['endpoint'], defaults={**data.validated_data, 'user': request.user})
        return Response(status=204)

    def delete(self, request):
        data = EndpointSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        PushSubscription.objects.filter(user=request.user, endpoint=data.validated_data['endpoint']).delete()
        return Response(status=204)
