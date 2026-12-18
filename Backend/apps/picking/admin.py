"""Read-only admin for discrepancies and return-to-shelf tasks.

See `apps/common/admin.py`. Resolving a discrepancy by hand here would skip the
notification the reporting picker is waiting for and the outbox event 1C is
waiting for; the order would look settled to a manager and unchanged to everyone else.
"""

from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.picking.models import Discrepancy, ReturnToShelfTask


@admin.register(Discrepancy)
class DiscrepancyAdmin(ReadOnlyAdmin):
    list_display = (
        "reported_at",
        "order",
        "type",
        "status",
        "qty_required",
        "qty_found",
        "reported_by",
        "forward_count",
    )
    list_filter = ("type", "status")
    search_fields = ("order__doc_number", "reported_by__username")
    date_hierarchy = "reported_at"
    list_select_related = ("order", "position", "reported_by", "forwarded_by")


@admin.register(ReturnToShelfTask)
class ReturnToShelfTaskAdmin(ReadOnlyAdmin):
    """Half of the conservation law: every unit scanned is either counted
    toward the order or queued here to go back on the shelf."""

    list_display = ("created_at", "item_name", "qty", "reason", "status", "returned_by",
                    "returned_at")
    list_filter = ("reason", "status")
    search_fields = ("item_name", "article__article", "order__doc_number")
    date_hierarchy = "created_at"
    list_select_related = ("order", "position", "article", "returned_by")
