"""Read-only admin for the catalogue. See `apps/common/admin.py` for why.

Barcodes come in through the spreadsheet import, which enforces BR-39's one
pack size per article per barcode and writes a `BarcodeImport` row recording
who imported what and which rows were rejected. A barcode typed in here would
carry none of that history.
"""

from django.contrib import admin

from apps.catalog.models import Article, Barcode, BarcodeImport
from apps.common.admin import ReadOnlyAdmin


@admin.register(Article)
class ArticleAdmin(ReadOnlyAdmin):
    list_display = ("article", "name", "department", "department_reviewed", "is_discontinued")
    list_filter = ("department", "department_reviewed", "is_discontinued")
    search_fields = ("article", "name")


@admin.register(Barcode)
class BarcodeAdmin(ReadOnlyAdmin):
    list_display = ("barcode", "article", "multiplier", "is_internal", "created_at")
    list_filter = ("is_internal",)
    search_fields = ("barcode", "article__article", "article__name")
    list_select_related = ("article",)


@admin.register(BarcodeImport)
class BarcodeImportAdmin(ReadOnlyAdmin):
    list_display = (
        "imported_at",
        "filename",
        "imported_by",
        "rows_total",
        "rows_inserted",
        "rows_updated",
        "rows_rejected",
    )
    date_hierarchy = "imported_at"
    list_select_related = ("imported_by",)
