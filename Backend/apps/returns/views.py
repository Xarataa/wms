"""Returns and flawed goods. Doc 04 §3, §5.4."""

from django.http import FileResponse
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.errors import WmsError, envelope
from apps.common.etag import conditional
from apps.common.permissions import IsClockedIn, IsManager
from apps.returns import services
from apps.returns.models import FlawedItem, FlawedSource
from apps.returns.serializers import (
    FlawedItemSerializer,
    FlawedListSerializer,
    FlawedUploadSerializer,
    GoodReturnResponseSerializer,
    GoodReturnSerializer,
    IdentifyResponseSerializer,
    IdentifySerializer,
    ProductSearchSerializer,
    WriteOffSerializer,
    flawed_row,
)

# How many rows the register returns. The same number the issue queue and the
# manager's order list use (`reports.views.PAGE_LIMIT`), named here rather than
# imported: `returns` does not otherwise depend on `reports`, and one manager
# list changing its page size should not silently move another's.
PAGE_LIMIT = 300


@extend_schema(request=IdentifySerializer, responses=IdentifyResponseSerializer)
@api_view(["POST"])
@permission_classes([IsClockedIn])
def identify_view(request):
    """POST /returns/identify — BR-25: no original order reference needed."""
    body = IdentifySerializer(data=request.data)
    body.is_valid(raise_exception=True)
    return Response(services.identify(body.validated_data["barcode"]))


@extend_schema(
    parameters=[
        OpenApiParameter(
            "q",
            str,
            description="Words to match against the product name, brand, or article.",
        )
    ],
    responses=ProductSearchSerializer,
)
@api_view(["GET"])
@permission_classes([IsClockedIn])
def search_products_view(request):
    """GET /returns/search?q= — BR-94, for goods that carry no barcode.

    `IsClockedIn`, the same guard the scan path carries: this is the same job by
    a different key, reached from the same screen, and a picker who is not on
    shift has no business recording a return either way.

    A `GET` rather than a `POST` because it is a read and it is typed into — the
    picker's app can cache and de-duplicate it as somebody types, which a POST
    would defeat.
    """
    return Response(services.search_by_name(request.query_params.get("q", "")))


@extend_schema(request=GoodReturnSerializer, responses={201: GoodReturnResponseSerializer})
@api_view(["POST"])
@permission_classes([IsClockedIn])
def good_return_view(request):
    """POST /returns/good — BR-26."""
    body = GoodReturnSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    record = services.record_good_return(
        request.user,
        article_id=body.validated_data["article"],
        qty=body.validated_data["qty"],
        customer_name=body.validated_data.get("customerName", ""),
        notes=body.validated_data.get("notes", ""),
        client_uuid=body.validated_data.get("clientUuid"),
    )
    return Response({"id": record.id, "article": record.article_id, "qty": record.qty}, status=201)


def _flawed_from_request(request, source: str):
    """`multipart/form-data`: article, qty, reason, photo (doc 04 §3).

    Both `reason` and `photo` are mandatory (BR-29); the service raises
    `REASON_REQUIRED` / `PHOTO_REQUIRED` rather than a generic validation error.
    """
    body = FlawedUploadSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    item = services.record_flawed(
        request.user,
        article_id=body.validated_data.get("article", ""),
        qty=body.validated_data["qty"],
        reason=body.validated_data.get("reason", ""),
        # Absent rather than empty: the service answers that with BR-29's
        # `PHOTO_REQUIRED`, which tells the picker what to do about it.
        photo=body.validated_data.get("photo"),
        source=source,
        client_uuid=body.validated_data.get("clientUuid"),
    )
    return Response(flawed_row(item), status=201)


@extend_schema(request=FlawedUploadSerializer, responses={201: FlawedItemSerializer})
@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
@permission_classes([IsClockedIn])
def flawed_return_view(request):
    """POST /returns/flawed — BR-27: a flawed customer return never enters stock."""
    return _flawed_from_request(request, FlawedSource.CUSTOMER_RETURN)


@extend_schema(request=FlawedUploadSerializer, responses={201: FlawedItemSerializer})
@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
@permission_classes([IsClockedIn])
def shelf_found_view(request):
    """POST /flawed/shelf-found — BR-30: this one *will* reduce 1C's stock."""
    return _flawed_from_request(request, FlawedSource.SHELF_FOUND)


@extend_schema(responses=FlawedListSerializer)
class FlawedRegisterView(APIView):
    """GET /manager/flawed?status= — BR-56, polled every 10 s.

    Paged, like the issue queue and the manager's order list, and for the reason
    those two were: this returned **every** flawed item ever recorded, on an
    endpoint polled every ten seconds, and the register only grows. BR-56 keeps
    a written-off item in it for ever, so the response has no natural ceiling.

    The ETag does not save it either. `conditional()` hashes the payload it is
    handed, so every row is fetched and serialised before anything can answer
    304 — it saves bandwidth, which was never the expensive part.

    `total` is the unpaged count, sent beside the page so the cap never presents
    its own edge as the whole record. Newest first and filterable by status, so
    the work waiting on a manager is what the first page holds.
    """

    permission_classes = [IsManager]

    def get(self, request):
        items = FlawedItem.objects.select_related("article", "reported_by").order_by(
            "-reported_at"
        )
        status = request.query_params.get("status")
        if status:
            items = items.filter(status=status)
        total = items.count()
        return conditional(
            request,
            {
                "total": total,
                "items": [flawed_row(i) for i in items[:PAGE_LIMIT]],
            },
        )


@extend_schema(request=WriteOffSerializer, responses=FlawedItemSerializer)
@api_view(["POST"])
@permission_classes([IsManager])
def write_off_view(request, item_id: int):
    """POST /manager/flawed/:id/write-off — BR-56, comment mandatory."""
    body = WriteOffSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    item = services.write_off(item_id, body.validated_data["comment"], actor=request.user)
    return Response(flawed_row(item))


@extend_schema(request=WriteOffSerializer, responses=FlawedItemSerializer)
@api_view(["POST"])
@permission_classes([IsManager])
def dismiss_flawed_view(request, item_id: int):
    """POST /manager/flawed/:id/not-flawed — the report was mistaken.

    Same body as the write-off: the comment is mandatory either way, because
    once the item leaves the register that comment is the only surviving record
    of the decision.
    """
    body = WriteOffSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    item = services.dismiss_flawed(item_id, body.validated_data["comment"], actor=request.user)
    return Response(flawed_row(item))


@extend_schema(responses={(200, "image/jpeg"): OpenApiTypes.BINARY})
@api_view(["GET"])
@permission_classes([IsManager])
def flawed_photo_view(request, item_id: int):
    """GET /manager/flawed/:id/photo — streamed, never served raw from disk.

    `410 PHOTO_PURGED` after the BR-79 retention window, because the record
    outlives the photo and the manager should be told which happened.
    """
    from django.conf import settings

    item = FlawedItem.objects.filter(pk=item_id).first()
    if item is None:
        raise WmsError("NOT_FOUND")
    if not item.photo_available:
        return Response(
            envelope("PHOTO_PURGED", {"days": settings.PHOTO_RETENTION_DAYS}), status=410
        )
    return FileResponse(item.photo.open("rb"), content_type="image/jpeg")
