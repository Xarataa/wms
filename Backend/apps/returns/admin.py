"""Read-only admin for returns. See `apps/common/admin.py`.

`photo` is shown as its stored filename, never as an image. `MEDIA_URL` is
`None` on purpose (doc 02 §5.8): BR-29 photos stream through a guarded view and
are never served raw off disk, and an admin page that rendered them would be a
second, unguarded route to the same files.
"""

from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.returns.models import FlawedItem, GoodReturn


@admin.register(FlawedItem)
class FlawedItemAdmin(ReadOnlyAdmin):
    list_display = (
        "reported_at",
        "item_name",
        "qty",
        "source",
        "status",
        "reported_by",
        "photo_deleted_at",
    )
    list_filter = ("source", "status")
    search_fields = ("item_name", "article__article", "reported_by__username")
    date_hierarchy = "reported_at"
    list_select_related = ("article", "reported_by", "written_off_by")

    def get_exclude(self, request, obj=None):
        """Keep `photo` off the page entirely.

        Django renders a read-only `FileField` as `<a href="{value.url}">`, and
        asking a photo for its `.url` raises `ValueError` — `MEDIA_URL` is
        `None` by design. The result was a 500 on the detail page of any item
        that actually had a photo, which is most of them. `photo_file` below
        shows the same information without touching the URL machinery.
        """
        return ["photo"]

    def get_readonly_fields(self, request, obj=None):
        fields = [name for name in super().get_readonly_fields(request, obj) if name != "photo"]
        return [*fields, "photo_file"]

    @admin.display(description="photo file")
    def photo_file(self, obj) -> str:
        """The stored filename, never the image. BR-79 empties this 14 days
        after the item is resolved, and the record outlives it."""
        return obj.photo.name or "—"


@admin.register(GoodReturn)
class GoodReturnAdmin(ReadOnlyAdmin):
    list_display = ("scanned_at", "item_name", "qty", "user", "customer_name")
    search_fields = ("item_name", "article__article", "customer_name", "user__username")
    date_hierarchy = "scanned_at"
    list_select_related = ("article", "user")
