"""Read-only admin for orders, positions and scans. See `apps/common/admin.py`.

This is the group where an editable admin would do real damage. A position's
`status` and `holder` are BR-02's one-position lock; changing them by hand
hands the same bottle to two pickers. `qty_picked` is deliberately *not* the
sum of the scans — when 1C shrinks an order below what was already collected
the count is clamped and the surplus becomes a return-to-shelf task — so
"correcting" it here breaks the conservation law `tests/test_warehouse_day.py`
asserts.
"""

from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.orders.models import Order, Position, Scan


@admin.register(Order)
class OrderAdmin(ReadOnlyAdmin):
    list_display = (
        "doc_year",
        "doc_number",
        "customer_name",
        "channel",
        "priority",
        "status",
        "business_date",
        "assigned_to",
        "is_deleted",
    )
    list_filter = ("status", "priority", "channel", "is_deleted")
    search_fields = ("doc_number", "customer_name", "customer_code", "external_guid")
    date_hierarchy = "business_date"
    list_select_related = ("assigned_to",)


@admin.register(Position)
class PositionAdmin(ReadOnlyAdmin):
    list_display = (
        "order",
        "line_name",
        "department",
        "qty_required",
        "qty_picked",
        "status",
        "holder",
    )
    list_filter = ("status", "department")
    search_fields = ("line_name", "article__article", "order__doc_number")
    list_select_related = ("order", "holder", "article")


@admin.register(Scan)
class ScanAdmin(ReadOnlyAdmin):
    """Scan rows are the true record of what left the shelf, kept even when a
    quantity is later clamped. Nothing may edit them (BR-75 voids, never
    deletes)."""

    list_display = ("scanned_at", "position", "user", "barcode", "multiplier", "qty_after",
                    "voided_at")
    list_filter = ("voided_reason",)
    search_fields = ("barcode", "user__username", "client_uuid")
    date_hierarchy = "scanned_at"
    list_select_related = ("position", "user")
