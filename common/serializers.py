from rest_framework import serializers


class ReasonSerializer(serializers.Serializer):
    """Toute action sensible demande un motif, conservé dans le journal."""

    reason = serializers.CharField(min_length=10, max_length=200, error_messages={'min_length': 'Expliquez la raison en quelques mots'})
