from rest_framework import serializers

from modules.notifications.choices import Platform
from modules.notifications.models import Notification


class DeviceSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)
    platform = serializers.ChoiceField(choices=Platform.choices)


class DeviceTokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)


class NotificationSerializer(serializers.ModelSerializer):
    title = serializers.CharField(read_only=True)
    body = serializers.CharField(read_only=True)

    class Meta:
        model = Notification
        fields = ("id", "kind", "title", "body", "target", "read_at", "created_at")


class NotificationPageSerializer(serializers.Serializer):
    "The inbox page: DRF's paginated envelope plus `unread`, the bell's count."

    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    unread = serializers.IntegerField()
    results = NotificationSerializer(many=True)


class RunResultSerializer(serializers.Serializer):
    created = serializers.IntegerField()
