"""Picker-facing order endpoints, and the stock library. Doc 04 §2, §4.

Guards: `A W C` — every order endpoint needs a clocked-in picker, which is
BR-70. `GET /stock` is the exception: guard `A`, either role.

The stock library lives here rather than in `catalog` because it combines three
things — catalog rows, live 1C totals, and locally reserved quantities. Only
`reservedStock` makes it more than a catalog read, and that is an orders
question. `catalog` cannot host it: `orders` already imports `catalog`, so the
reverse edge would close a cycle.
"""

from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog import services as catalog_services
from apps.common.etag import conditional
from apps.common.permissions import IsActiveAccount, IsClockedIn
from apps.common.timeutils import iso, now
from apps.integration.client import get_onec_client
from apps.orders import services
from apps.orders.models import Order
from apps.orders.serializers import (
    OrderDetailSerializer,
    OrderListSerializer,
    StockResponseSerializer,
    order_card,
    order_detail,
)

STOCK_PAGE_SIZE = 50  # one live 1C lookup per page, never a bulk copy (BR-82)



@extend_schema(responses=StockResponseSerializer)
class StockView(APIView):
    """GET /stock?q= — BR-33, BR-82.

    `totalStock` is fetched live from 1C **per product** — brand and article
    together (BR-82, BR-90) — and combined with locally computed
    `reservedStock` at query time. There is no stock table, so nothing drifts
    and nothing needs reconciling.

    Asking per article alone would add two manufacturers' stock into one number
    and show a picker a shelf that is half somebody else's goods.

    This is the only feature that depends on 1C being reachable; nothing on the
    picking path does.
    """

    permission_classes: list[type[BasePermission]] = [IsActiveAccount]

    def get(self, request):
        query = request.query_params.get("q", "").strip()
        matches = catalog_services.search_articles(query)
        # The unpaged count, beside the page. Without it the cap presents its
        # own edge as the whole library: a picker searching a broad term saw
        # fifty rows with nothing saying there were four hundred, and no way to
        # know their product was one of the ones cut off. Both manager lists
        # already send a `total` for exactly this reason.
        #
        # Named `matching_products`, not `total`: the loop below already uses
        # `total` for one article's stock figure, so the obvious name here is
        # shadowed by the time the response is built — and the payload then
        # carries the last row's quantity where the match count belongs.
        matching_products = matches.count()
        articles = list(matches[:STOCK_PAGE_SIZE])
        ids = [a.pk for a in articles]

        totals = get_onec_client().get_stock(ids) if ids else {}
        reserved = services.reserved_stock(ids)

        items = []
        for article in articles:
            total = totals.get(article.pk, 0)
            held = reserved.get(article.pk, 0)
            row = {
                "key": article.pk,
                "brand": article.brand,
                "article": article.article,
                "itemName": article.name,
                "department": article.department,
                "totalStock": total,
                "reservedStock": held,
                "availableStock": total - held,  # BR-22
            }
            # BR-33: only managers see prices, and the serialiser is what
            # enforces it — never the client.
            if request.user.is_manager and article.unit_price is not None:
                row["unitPrice"] = str(article.unit_price)
            items.append(row)

        return Response(
            {"total": matching_products, "items": items, "stockAsOf": iso(now())}
        )


@extend_schema_view(
    get=extend_schema(operation_id="orders_list", responses=OrderListSerializer),
)
class OrderListView(APIView):
    """GET /orders?scope=active|past&view=team|all&q= — polled every 3 s."""

    permission_classes: list[type[BasePermission]] = [IsClockedIn]

    def get(self, request):
        scope = request.query_params.get("scope", "active")
        view = request.query_params.get("view", "team")
        query = request.query_params.get("q", "").strip()

        orders = list(
            services.orders_for_picker(
                request.user, scope=scope, view=view, query=query
            ).select_related("assigned_to")
        )
        groups = services.group_order_numbers_map(orders)
        payload = {
            "orders": [
                order_card(order, user=request.user, group_numbers=groups[order.pk])
                for order in orders
            ]
        }
        return conditional(request, payload)


@extend_schema_view(
    get=extend_schema(operation_id="orders_detail", responses=OrderDetailSerializer),
)
class OrderDetailView(APIView):
    permission_classes: list[type[BasePermission]] = [IsClockedIn]

    def get(self, request, order_id: int):
        order = get_object_or_404(Order, pk=order_id, is_deleted=False)
        # BR-55: the all-items toggle is read-only, so the server refuses to
        # mark anything claimable in that view.
        read_only = request.query_params.get("view") == "all"
        payload = order_detail(order, user=request.user, read_only=read_only)
        return conditional(request, payload)
