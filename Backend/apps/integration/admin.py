"""Read-only admin for the 1C inbox and outbox. See `apps/common/admin.py`.

The outbox is the closest thing here to a queue an operator would want to
poke — and the worst thing to poke. Marking a row delivered by hand tells this
system 1C received something it never received; deleting an undelivered row
loses the event silently, because nothing would ever send it. Both look
like tidying and both end as a warehouse and a ledger that disagree. Use
`manage.py reconcile_orders` and `flag_stalled_outbox`, which are idempotent.
"""

from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.integration.models import InboxEvent, OutboxEvent


@admin.register(InboxEvent)
class InboxEventAdmin(ReadOnlyAdmin):
    list_display = ("received_at", "event_type", "idempotency_key", "processed_at", "has_error")
    list_filter = ("event_type",)
    search_fields = ("idempotency_key",)
    date_hierarchy = "received_at"

    @admin.display(boolean=True, description="error")
    def has_error(self, obj) -> bool:
        """A boolean tick rather than the text: errors here are stack traces,
        and one of them would push every other column off the screen."""
        return bool(obj.error)


@admin.register(OutboxEvent)
class OutboxEventAdmin(ReadOnlyAdmin):
    list_display = (
        "created_at",
        "event_type",
        "idempotency_key",
        "delivered_at",
        "attempts",
        "stalled_alerted_at",
    )
    list_filter = ("event_type",)
    search_fields = ("idempotency_key",)
    date_hierarchy = "created_at"
