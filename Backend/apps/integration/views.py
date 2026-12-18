"""The 1C-facing endpoints. Doc 04 §7.

These are the only routes not guarded by a session. They are guarded by the
shared secret and an HMAC signature over the raw body (BR-66), and in production
also by an IP restriction in Caddy (doc 02 §11).
"""

import logging

from django.db import transaction
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.services import upsert_article
from apps.common.errors import WmsError
from apps.common.timeutils import iso
from apps.integration import services
from apps.integration.client import get_onec_client
from apps.integration.onec import OneCProduct, discontinued_flag, order_from_payload
from apps.integration.serializers import (
    OpenOrdersSerializer,
    OrderReferenceSerializer,
    ResyncRequestSerializer,
    ResyncSerializer,
    WebhookAcceptedSerializer,
)
from apps.orders import services as order_services
from apps.orders.models import Order, OrderStatus

logger = logging.getLogger("wms.integration")

ORDER_EVENTS = {"order.created", "order.updated", "order.deleted"}
PRODUCT_EVENTS = {"product.created", "product.updated", "product.discontinued"}


class OneCEndpoint(APIView):
    """Shared-secret authentication, and nothing session-based."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def initial(self, request, *args, **kwargs):
        # Before the body is parsed, because that is where the damage shows.
        self._require_utf8(request)
        super().initial(request, *args, **kwargs)

    @staticmethod
    def _require_utf8(request) -> None:
        """BR-66: UTF-8 both directions, and this is the direction that bites.

        Older 1C configurations and file exchange default to **Windows-1251**,
        which holds Russian perfectly and **cannot represent Georgian at all** —
        not as a wrong character, as no character. A payload declared in it has
        already lost every customer name before it arrived here, and nothing on
        this side can recover them.

        Left alone, the failure is a `UnicodeDecodeError` reported as a JSON
        parse error, which sends a 1C developer looking at their JSON. Named
        instead, so the answer is in the message.

        Only the declared charset is checked. Undeclared cp1251 still fails,
        because the bytes are not valid UTF-8 — loudly, if less helpfully.
        """
        charset = (getattr(request, "content_params", None) or {}).get("charset")
        if charset and charset.strip().lower() not in {"utf-8", "utf8"}:
            raise WmsError("NON_UTF8_PAYLOAD", {"charset": charset})

    def authorize(self, request) -> None:
        # BR-66: HTTPS plus a shared secret that signs each request body.
        services.verify_signature(request.body, request.headers.get("X-Signature"))


@extend_schema(request=None, responses=WebhookAcceptedSerializer)
@method_decorator(csrf_exempt, name="dispatch")
class WebhookView(OneCEndpoint):
    """POST /1c/webhook — BR-62, BR-63, BR-64, BR-81.

    Insert into the inbox first, then process. A key that has already been
    applied successfully means 1C is replaying, so answer 200 and do nothing;
    one whose earlier attempt failed or never finished is processed again.
    `record_inbound` owns that decision — this view only parses and answers.
    """

    def post(self, request):
        self.authorize(request)

        key = request.headers.get("X-Idempotency-Key")
        if not key:
            raise WmsError("IDEMPOTENCY_KEY_REQUIRED")

        body = request.data
        event_type = body.get("eventType", "")

        try:
            event = services.record_inbound(key, event_type, body)
        except services.DuplicateEvent:
            logger.info("inbox_replay key=%s", key)
            return Response({"status": "duplicate"}, status=200)

        # The stored row, never `body`. For a first delivery the two are the
        # same object; for a retry the stored one is what this key means (BR-64),
        # and processing the request's body instead would let a second delivery
        # carrying different content apply it.
        try:
            result = self._process(event.event_type, event.payload)
        except WmsError as exc:
            # The raw payload is already stored, so a rejection stays
            # diagnosable and replayable rather than lost.
            services.mark_processed(event, error=f"{exc.code}: {exc.message}")
            raise
        except Exception as exc:  # noqa: BLE001
            services.mark_processed(event, error=str(exc))
            logger.exception("webhook_failed key=%s", key)
            raise

        services.mark_processed(event)
        return Response({"status": "accepted", **result})

    def _process(self, event_type: str, body: dict) -> dict:
        if event_type in {"order.created", "order.updated"}:
            payload = order_from_payload(body["order"])
            order = order_services.apply_order_payload(payload)
            return {"orderId": order.id}

        if event_type == "order.deleted":
            # BR-63: deletion is explicit. Absence of a message never implies it.
            ref = OrderReferenceSerializer(data=body.get("order") or {})
            if not ref.is_valid():
                # Raised as a `WmsError` rather than letting DRF's own exception
                # through, so the inbox row records the *code* — BR-64 keeps
                # these to be diagnosed and replayed later, and a stringified
                # DRF error is not something anybody greps for.
                raise WmsError("VALIDATION_ERROR", {"fields": ref.errors})
            order = order_services.delete_order(
                ref.validated_data["docYear"], ref.validated_data["docNumber"]
            )
            return {"orderId": order.id if order else None}

        if event_type in PRODUCT_EVENTS:
            return {"article": self._apply_product(event_type, body)}

        raise WmsError("UNKNOWN_EVENT_TYPE", {"eventType": event_type})

    @staticmethod
    def _apply_product(event_type: str, body: dict) -> str:
        """1C owns article, name, and price (BR-59). The WMS owns the department."""
        from decimal import Decimal

        raw = body["product"]
        product = OneCProduct(
            article=str(raw["article"]),
            name=raw["name"],
            # BR-91, doc 07 §3.3: preferred over the parsed name when sent.
            brand=raw.get("brand"),
            unit=raw.get("unit", "ცალი"),
            unit_price=Decimal(str(raw["unitPrice"])) if raw.get("unitPrice") else None,
            is_discontinued=WebhookView._discontinued(event_type, raw),
        )
        article, _created = upsert_article(product)
        return article.pk

    @staticmethod
    def _discontinued(event_type: str, raw: dict) -> bool | None:
        """Whether this message says the product is off sale, or says nothing.

        This used to read `event_type == "product.discontinued"`, which turned
        every *other* product event into an assertion that the product is on
        sale. So an ordinary `product.updated` — a price change, a renamed
        line — silently put a discontinued product back: orderable again, and
        back in the manager's unreviewed and no-barcode queues as work somebody
        had already dealt with. Certain to happen, because price updates are
        routine.

        Doc 07 §3.3 already puts `isDiscontinued` on the product itself, so the
        stated value is what decides, and it is what lets 1C reinstate a product
        deliberately.

        Where the field is absent, only `product.discontinued` carries meaning.
        The other two say nothing, and `None` is how `upsert_article` is told to
        leave the stored value where it is.
        """
        stated = discontinued_flag(raw)
        if stated is not None:
            return stated
        return True if event_type == "product.discontinued" else None


@extend_schema(responses=OpenOrdersSerializer)
@method_decorator(csrf_exempt, name="dispatch")
class ReconcileOpenOrdersView(OneCEndpoint):
    """GET /1c/reconcile/open-orders — BR-65.

    Webhooks lose messages silently, and nothing polls the inbound side, so
    without this nothing would notice (risk R-9).
    """

    def get(self, request):
        self.authorize(request)
        open_orders = Order.objects.filter(is_deleted=False, status=OrderStatus.ACTIVE)
        return Response(
            {
                "orders": [
                    {
                        "docYear": o.doc_year,
                        "docNumber": o.doc_number,
                        "guid": o.external_guid,
                        "receivedAt": iso(o.received_at),
                        "positions": o.positions.count(),
                    }
                    for o in open_orders
                ]
            }
        )


@extend_schema(request=ResyncRequestSerializer, responses=ResyncSerializer)
@method_decorator(csrf_exempt, name="dispatch")
class ResyncView(OneCEndpoint):
    """POST /1c/reconcile/resync — 1C asks the WMS to re-pull one order (BR-65)."""

    def post(self, request):
        self.authorize(request)
        body = ResyncRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        doc_year = body.validated_data["docYear"]
        doc_number = body.validated_data["docNumber"]

        payload = get_onec_client().get_order(doc_year, doc_number)
        if payload is None:
            # 1C no longer has it, so the WMS should not either (BR-63).
            with transaction.atomic():
                order_services.delete_order(doc_year, doc_number)
            return Response({"status": "deleted"})

        order = order_services.apply_order_payload(payload)
        return Response({"status": "resynced", "orderId": order.id})
