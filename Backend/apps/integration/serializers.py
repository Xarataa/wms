"""Wire shapes for the 1C boundary. Doc 04 §7, doc 02 §3.4.

The **response** shapes exist for the OpenAPI document. Without them
`drf-spectacular` cannot guess a plain-dict response and emits the path with an
empty body, so the whole `/api/1c/**` surface arrived at the client's 1C developers
undocumented — which is exactly the risk (R-1, R-2) the fake adapter exists to
contain.

The **request** shapes are validation, and used to be documentation too. Every
one of them described exactly the right thing while the views read
`request.data` raw and coerced with a bare `int(...)`, so a missing `docYear`
or a malformed body raised inside the view and left as an unenvelope 500 — on
the endpoints another company's
developers integrate against, where a named 400 is worth more than anywhere
else in the system.
"""

from rest_framework import serializers


class WebhookAcceptedSerializer(serializers.Serializer):
    """`status` is `accepted` for new work, `duplicate` when 1C is replaying."""

    status = serializers.ChoiceField(choices=["accepted", "duplicate", "ignored"])
    orderId = serializers.IntegerField(required=False, allow_null=True)
    article = serializers.CharField(required=False, allow_null=True)


class OpenOrderRefSerializer(serializers.Serializer):
    docYear = serializers.IntegerField()
    docNumber = serializers.CharField()
    guid = serializers.CharField(allow_null=True)
    receivedAt = serializers.CharField()
    positions = serializers.IntegerField()


class OpenOrdersSerializer(serializers.Serializer):
    orders = OpenOrderRefSerializer(many=True)


class OrderReferenceSerializer(serializers.Serializer):
    """The pair that identifies an order (BR-68): a year and a document number.

    `docNumber` is a string because it is one — 1C's numbering resets yearly and
    is typed freely, so it is not arithmetic. A JSON number coerces cleanly.
    """

    docYear = serializers.IntegerField()
    docNumber = serializers.CharField()


class ResyncRequestSerializer(OrderReferenceSerializer):
    """POST /1c/reconcile/resync — BR-65."""


class ResyncSerializer(serializers.Serializer):
    """`deleted` when 1C no longer has the order, `resynced` when it does."""

    status = serializers.ChoiceField(choices=["resynced", "deleted"])
    orderId = serializers.IntegerField(required=False)
