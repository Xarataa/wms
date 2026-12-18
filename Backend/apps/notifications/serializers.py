"""Response shapes for the notification feed. Doc 02 §3.4.

These live beside the models they describe rather than in `common`, so that
`common` stays a leaf every other app can depend on without cycles.
"""

from rest_framework import serializers


class NotificationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    type = serializers.CharField()
    title = serializers.CharField()
    body = serializers.CharField()
    orderId = serializers.IntegerField(allow_null=True)
    createdAt = serializers.CharField()
    readAt = serializers.CharField(allow_null=True)


class NotificationListSerializer(serializers.Serializer):
    notifications = NotificationSerializer(many=True)
    unread = serializers.IntegerField()


class PushTokenSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=512)
    userAgent = serializers.CharField(max_length=255, required=False, allow_blank=True)
