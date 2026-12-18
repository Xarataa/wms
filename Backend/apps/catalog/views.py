"""The manager's catalog screens. Doc 04 §5.5.

The stock library (`GET /stock`) is served from `orders.views`: it combines
catalog rows with live 1C totals and locally reserved quantities, and `catalog`
must not import `orders` — `orders` already imports `catalog`, so that edge
would close a cycle.
"""

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog import services
from apps.catalog.serializers import (
    ArticleDepartmentSerializer,
    ArticleListSerializer,
    ArticleSerializer,
    DepartmentSerializer,
    RenumberSerializer,
)
from apps.common.etag import conditional
from apps.common.permissions import IsManager

# How many articles one response carries. The screen shows the total beside it
# and asks the manager to narrow the search rather than paging — the two lists
# that matter (unreviewed, no barcode) are work queues that should be emptied,
# not browsed.
PAGE_LIMIT = 500


@extend_schema(responses=ArticleListSerializer)
class ArticleListView(APIView):
    """GET /manager/articles?filter=unreviewed|no-barcode|all&q= — BR-36, R-10."""

    permission_classes = [IsManager]

    def get(self, request):
        which = request.query_params.get("filter", "all")
        query = request.query_params.get("q", "").strip()
        matches = services.search_articles(query, filter=which)
        # One count, then one page. The count is what lets the screen say "500
        # of 1840" rather than presenting a cut-off list as the whole catalogue.
        total = matches.count()
        payload = {
            "total": total,
            "articles": [
                {
                    "key": a.pk,
                    "brand": a.brand,
                    "article": a.article,
                    "itemName": a.name,
                    "unit": a.unit,
                    "department": a.department,
                    "departmentReviewed": a.department_reviewed,
                    "replacedBy": a.replaced_by_id,
                    # The annotation, not `a.has_barcodes` — that property is a
                    # query each, and this list runs to five hundred rows.
                    "hasBarcodes": a.barcode_exists,
                    # Prefetched, so this stays one query for the whole page.
                    "barcodes": [
                        {
                            "barcode": b.barcode,
                            "multiplier": b.multiplier,
                            "isInternal": b.is_internal,
                            "source": b.source,
                        }
                        for b in a.barcodes.all()
                    ],
                    "isDiscontinued": a.is_discontinued,
                    "unitPrice": str(a.unit_price) if a.unit_price is not None else None,
                }
                for a in matches[:PAGE_LIMIT]
            ],
        }
        return conditional(request, payload)


@extend_schema(request=DepartmentSerializer, responses=ArticleDepartmentSerializer)
@api_view(["PATCH"])
@permission_classes([IsManager])
def set_department_view(request, article_id: str):
    """PATCH /manager/articles/:article — confirms the mapping (BR-36)."""
    body = DepartmentSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    article = services.set_department(
        article_id, body.validated_data["department"], actor=request.user
    )
    return Response(
        {
            "key": article.pk,
            "brand": article.brand,
            "article": article.article,
            "department": article.department,
            "departmentReviewed": article.department_reviewed,
        }
    )


@extend_schema(request=RenumberSerializer, responses=ArticleSerializer)
@api_view(["POST"])
@permission_classes([IsManager])
def renumber_article_view(request, article_id: str):
    """POST /manager/articles/:article/renumbered — BR-89.

    1C renumbers a product every few months and the warehouse keeps boxes under
    the old number for months after. Recording the link lets a box scanning as
    either number satisfy an order line naming either, in both directions.

    A manager only, and audited: two articles linked here are treated as one
    product, so a wrong link would let a picker scan the wrong goods and be
    believed.
    """
    body = RenumberSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    replacement = body.validated_data.get("replacedBy") or None
    article = services.link_renumbered(article_id, replacement, actor=request.user)
    return Response(
        {
            "key": article.pk,
            "brand": article.brand,
            "article": article.article,
            "itemName": article.name,
            "unit": article.unit,
            "department": article.department,
            "departmentReviewed": article.department_reviewed,
            "replacedBy": article.replaced_by_id,
            "hasBarcodes": article.barcodes.exists(),
            "barcodes": [_barcode_row(b) for b in services.barcodes_for(article.pk)],
            "isDiscontinued": article.is_discontinued,
            "unitPrice": str(article.unit_price) if article.unit_price is not None else None,
        }
    )


def _barcode_row(barcode) -> dict:
    return {
        "barcode": barcode.barcode,
        "multiplier": barcode.multiplier,
        "isInternal": barcode.is_internal,
        "source": barcode.source,
    }


@extend_schema(
    responses={
        (200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"): (
            OpenApiTypes.BINARY
        )
    }
)
@api_view(["GET"])
@permission_classes([IsManager])
def barcode_export_view(request):
    """GET /manager/barcodes/export — the department mapping (the WMS's own
    record, BR-46) beside the barcodes it holds from 1C, as one spreadsheet."""
    import io

    workbook = services.export_catalog()
    buffer = io.BytesIO()
    workbook.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="barcodes.xlsx"'
    return response
