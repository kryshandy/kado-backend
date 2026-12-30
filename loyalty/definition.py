from rest_framework import serializers

MAX = 100_000_000


class RewardSerializer(serializers.Serializer):
    type = serializers.ChoiceField(['PERCENT_DISCOUNT', 'AMOUNT_DISCOUNT', 'FREE_ITEM', 'GIFT'])
    value = serializers.IntegerField(min_value=1, max_value=MAX, allow_null=True, default=None)
    label = serializers.CharField(min_length=2, max_length=120)
    maxDiscountAmount = serializers.IntegerField(min_value=1, max_value=MAX, allow_null=True, default=None)
    validDays = serializers.IntegerField(min_value=1, max_value=730, default=30)

    def validate(self, data):
        if data['type'] == 'PERCENT_DISCOUNT' and not (data['value'] and data['value'] <= 100):
            raise serializers.ValidationError({'value': 'Pourcentage entre 1 et 100'})
        if data['type'] == 'AMOUNT_DISCOUNT' and not data['value']:
            raise serializers.ValidationError({'value': 'Montant obligatoire'})
        return data


class TierSerializer(serializers.Serializer):
    threshold = serializers.IntegerField(min_value=1, max_value=MAX)
    reward = RewardSerializer()


class PointsSerializer(serializers.Serializer):
    amount = serializers.IntegerField(min_value=1, max_value=MAX)
    points = serializers.IntegerField(min_value=1, max_value=MAX)


class CounterSerializer(serializers.Serializer):
    type = serializers.ChoiceField(['STAMPS', 'POINTS', 'CUMULATIVE_AMOUNT'])
    unit = serializers.CharField(max_length=20, default='achat')
    per = PointsSerializer(required=False)

    def validate(self, data):
        if data['type'] == 'POINTS' and 'per' not in data:
            raise serializers.ValidationError({'per': 'Combien de FCFA pour un point ?'})
        return data


class TimeWindowSerializer(serializers.Serializer):
    start = serializers.RegexField(r'^([01]\d|2[0-3]):[0-5]\d$')
    end = serializers.RegexField(r'^([01]\d|2[0-3]):[0-5]\d$')


class ConditionsSerializer(serializers.Serializer):
    minAmount = serializers.IntegerField(min_value=0, max_value=MAX, default=0)
    daysOfWeek = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=7), allow_empty=False, default=lambda: [1, 2, 3, 4, 5, 6, 7])
    timeWindows = TimeWindowSerializer(many=True, default=list)
    storeIds = serializers.ListField(child=serializers.UUIDField(format='hex_verbose'), default=list)

    def validate_storeIds(self, value):
        return [str(v) for v in value]  # le JSON en base ne connaît pas les UUID


def _max_credits_per_client_per_day(counter_type):
    """Return the default max credits per client per day based on counter type."""
    if counter_type == 'STAMPS':
        return 1
    return 3


class LimitsSerializer(serializers.Serializer):
    maxCreditsPerClientPerDay = serializers.IntegerField(
        min_value=1, max_value=50, allow_null=True, required=False
    )
    maxPointsPerTransaction = serializers.IntegerField(min_value=1, max_value=MAX, allow_null=True, default=None)


class DefinitionSerializer(serializers.Serializer):
    """Une règle de fidélité. Exemples complets : contrats/regles.json"""

    name = serializers.CharField(min_length=2, max_length=80)
    counter = CounterSerializer()
    conditions = ConditionsSerializer()
    tiers = TierSerializer(many=True, allow_empty=False, max_length=5)
    cycle = serializers.ChoiceField(['RESET', 'CARRY_OVER'], default='RESET')
    limits = LimitsSerializer(required=False)

    def validate(self, data):
        # Appliquer la limite par défaut si non fournie, en fonction du type de contre
        limits = data.setdefault('limits', {})
        limits.setdefault('maxCreditsPerClientPerDay', _max_credits_per_client_per_day(data['counter']['type']))
        limits.setdefault('maxPointsPerTransaction', None)
        return data

    def validate_tiers(self, tiers):
        thresholds = [t['threshold'] for t in tiers]
        if thresholds != sorted(set(thresholds)):
            raise serializers.ValidationError('Les paliers doivent être croissants')
        return tiers
