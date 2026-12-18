"""Returns and flawed goods request and response shapes. Doc 04 §3, §5.4."""

from rest_framework import serializers

from apps.common.timeutils import iso
from apps.returns.models import FlawedItem, FlawedSource, FlawedStatus


class IdentifySerializer(serializers.Serializer):
    barcode = serializers.CharField(max_length=64)


class GoodReturnSerializer(serializers.Serializer):
    # BR-90: this is the product key, brand and article together (192), not a
    # barcode (64) and not the article number alone (64).
    article = serializers.CharField(max_length=192)
    qty = serializers.IntegerField(min_value=1, default=1)
    customerName = serializers.CharField(max_length=255, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    # doc 02 §9.1: a retry after a lost response must not record twice.
    clientUuid = serializers.UUIDField(required=False, allow_null=True)


class WriteOffSerializer(serializers.Serializer):
    comment = serializers.CharField(max_length=2000, allow_blank=True)


# --------------------------------------------------------------------------
# Response shapes — doc 02 §3.4
# --------------------------------------------------------------------------


class IdentifyResponseSerializer(serializers.Serializer):
    # BR-90: `key` is what identifies the product and what the write endpoints
    # take back; `brand` and `article` are the two halves a person reads. Doc 04
    # §3 documented `brand` from the start and it was never sent, while
    # `article` carried the key — so the screen printed a database join.
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    itemName = serializers.CharField()
    multiplier = serializers.IntegerField()
    department = serializers.CharField()


class ProductSearchSerializer(serializers.Serializer):
    """BR-94. **The same shape as a scan**, so one screen holds one type.

    `total` beside a capped page: a picker who has typed two letters should be
    told to keep typing, not handed the first 25 of four hundred products with
    one tap standing between the wrong one and a record.
    """

    total = serializers.IntegerField()
    items = IdentifyResponseSerializer(many=True)


class GoodReturnResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    article = serializers.CharField()
    qty = serializers.IntegerField()


class FlawedItemSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    brand = serializers.CharField()  # BR-90
    article = serializers.CharField()
    itemName = serializers.CharField()
    source = serializers.ChoiceField(choices=FlawedSource.choices)  # BR-30
    qty = serializers.IntegerField()
    reason = serializers.CharField()
    # Declared as choices so the generated TypeScript is a union rather than
    # `string`. A bare CharField here is what let a screen key its status labels
    # off the wrong enum entirely and compile cleanly (see doc 06).
    status = serializers.ChoiceField(choices=FlawedStatus.choices)
    reportedBy = serializers.CharField()
    reportedAt = serializers.CharField()
    managerComment = serializers.CharField(allow_null=True)
    writtenOffAt = serializers.CharField(allow_null=True)
    dismissedAt = serializers.CharField(allow_null=True)
    photoAvailable = serializers.BooleanField()  # false once BR-79 has purged it


class FlawedListSerializer(serializers.Serializer):
    # The unpaged count, beside the page. Without it the cap reads as the whole
    # register, which is how a screen comes to show "12 awaiting a decision"
    # above a list that is not all of them.
    total = serializers.IntegerField()
    items = FlawedItemSerializer(many=True)


class FlawedUploadSerializer(serializers.Serializer):
    """`multipart/form-data`. Both `reason` and `photo` are mandatory (BR-29).

    **This was wired into `@extend_schema` and never instantiated**, so none of
    it ran: the view read `request.data` and `request.FILES` raw. `qty=abc`
    raised `ValueError` and a text file renamed `.jpg` reached `Image.open` and
    raised `UnidentifiedImageError` — both unenvelope 500s, on an endpoint a
    picker reaches while standing at a shelf holding damaged goods. Worse, the
    app reads a non-JSON 500 as a `NetworkError`, which `isRetryable` reports as
    worth retrying, so it retries a request that can never succeed.

    **Nothing is `required`, and that is the deliberate part.** BR-29's two
    rules are answered by the service with `REASON_REQUIRED` and
    `PHOTO_REQUIRED`, which say what to do about them; marking either required
    here would pre-empt both with a generic validation error and lose the
    designed state. What this catches is shape — a quantity that is not a whole
    number above zero, and a file that is not a decodable image.
    """

    article = serializers.CharField(max_length=192, required=False, allow_blank=True)
    qty = serializers.IntegerField(min_value=1, default=1)
    reason = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    photo = serializers.ImageField(required=False, allow_null=True)
    clientUuid = serializers.UUIDField(required=False, allow_null=True)


def flawed_row(item: FlawedItem) -> dict:
    return {
        "id": item.id,
        # BR-90: the key joins brand and article; a screen shows them apart.
        "brand": item.article.brand,
        "article": item.article.article,
        "itemName": item.item_name,
        "source": item.source,  # BR-30
        "qty": item.qty,
        "reason": item.reason,
        "status": item.status,
        "reportedBy": item.reported_by.full_name,
        "reportedAt": iso(item.reported_at),
        "managerComment": item.manager_comment,
        "writtenOffAt": iso(item.written_off_at),
        # Separate from the write-off stamp so the screen can say which decision
        # was made and by whom (BR-31), without an audit reading as though stock
        # was written off when it was not.
        "dismissedAt": iso(item.dismissed_at),
        "photoAvailable": item.photo_available,  # false once BR-79 has purged it
    }
