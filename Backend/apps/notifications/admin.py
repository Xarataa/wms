"""Read-only admin for notifications and push registrations.

See `apps/common/admin.py`. The notification rows are the real record — push
delivery is a convenience on top — so marking one read here would hide it from
the picker who still has not seen it.
"""

from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.notifications.models import Notification, PushSubscription


@admin.register(Notification)
class NotificationAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "user", "type", "title", "read_at")
    list_filter = ("type",)
    search_fields = ("user__username", "title", "body")
    date_hierarchy = "created_at"
    list_select_related = ("user", "order")


@admin.register(PushSubscription)
class PushSubscriptionAdmin(ReadOnlyAdmin):
    list_display = ("user", "created_at", "last_seen_at", "failure_count", "user_agent")
    search_fields = ("user__username", "token")
    date_hierarchy = "created_at"
    list_select_related = ("user",)
