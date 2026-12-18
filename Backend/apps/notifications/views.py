"""The notification feed and push registration. Doc 04 §5, BR-35, BR-53, BR-76."""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.etag import conditional
from apps.common.permissions import IsActiveAccount
from apps.common.timeutils import iso, now
from apps.notifications.models import Notification, PushSubscription
from apps.notifications.serializers import NotificationListSerializer, PushTokenSerializer


@extend_schema_view(
    get=extend_schema(responses=NotificationListSerializer),
    # POST marks everything read and carries no body; saying so explicitly keeps
    # the endpoint in the OpenAPI document instead of being dropped.
    post=extend_schema(request=None, responses={204: None}),
)
class NotificationListView(APIView):
    """The banner feed behind BR-35, BR-53, and BR-76."""

    permission_classes = [IsActiveAccount]

    def get(self, request):
        rows = Notification.objects.filter(user=request.user)[:50]
        payload = {
            "notifications": [
                {
                    "id": n.id,
                    "type": n.type,
                    "title": n.title,
                    "body": n.body,
                    "orderId": n.order_id,
                    "createdAt": iso(n.created_at),
                    "readAt": iso(n.read_at),
                }
                for n in rows
            ],
            "unread": Notification.objects.filter(user=request.user, read_at__isnull=True).count(),
        }
        return conditional(request, payload)

    def post(self, request):
        """Mark everything read. There is nothing finer worth the round trip."""
        Notification.objects.filter(user=request.user, read_at__isnull=True).update(read_at=now())
        return Response(status=204)


@extend_schema(request=PushTokenSerializer, responses={204: None})
@api_view(["POST"])
@permission_classes([IsActiveAccount])
def push_subscribe_view(request):
    """Register one FCM token for this installed app.

    **A token already registered to somebody else moves to the caller, and that
    is deliberate.** The token is a device's address, not a person's: the client's eight
    pickers work from a pool of handsets, so picker B signing in on the phone
    picker A used yesterday gets the same FCM registration token, and BR-53's
    notifications have to follow the person now holding it. Refusing the move
    would send B's work to a phone in A's pocket.

    That is why `token` is the key rather than `user` — see the model, which
    keeps one row per installed app so somebody can hold a phone and a desktop
    at once.

    What it costs is that anyone holding a token could take it off its owner,
    who would then stop receiving push. They would need the token itself, which
    is a long opaque value issued by FCM to that device — and the banner feed is
    polled anyway (doc 04 §6), so push is the fast path rather than the only one.
    """
    body = PushTokenSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    PushSubscription.objects.update_or_create(
        token=body.validated_data["token"],
        defaults={
            "user": request.user,
            "user_agent": body.validated_data.get("userAgent") or None,
            "last_seen_at": now(),
        },
    )
    return Response(status=204)
