"""Notifications and push subscriptions. Doc 03 §9.

Fan-out targets clocked-in pickers on the affected team (BR-35, BR-53) and both
managers for discrepancy and flawed-item types (BR-76).
"""

from django.db import models
from django.db.models import Q


class NotificationType(models.TextChoices):
    ORDER_NEW = "order_new", "ახალი შეკვეთა"
    ORDER_UPDATED = "order_updated", "შეკვეთა განახლდა"
    ORDER_DELETED = "order_deleted", "შეკვეთა წაიშალა"
    FORCE_RELEASED = "force_released", "პოზიცია გათავისუფლდა"
    DISCREPANCY_REPORTED = "discrepancy_reported", "შეუსაბამობა"
    FLAWED_REPORTED = "flawed_reported", "დაზიანებული საქონელი"
    CATALOG_GAP = "catalog_gap", "შტრიხკოდი აკლია"
    OUTBOX_STALLED = "outbox_stalled", "1C-სთან კავშირი"
    RECONCILE_DIVERGENCE = "reconcile_divergence", "შეუთანხმებლობა 1C-სთან"


class Notification(models.Model):
    """BR-35, BR-53, BR-76."""

    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="notifications"
    )
    type = models.CharField(max_length=32, choices=NotificationType.choices)
    title = models.CharField(max_length=255)
    body = models.TextField()
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["user", "created_at"],
                condition=Q(read_at__isnull=True),
                name="ix_notification_unread",
            )
        ]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.type} -> {self.user_id}"


class PushSubscription(models.Model):
    """One FCM registration token per installed PWA (doc 02 §3, BR-35).

    A person can have the phone and the desktop installed at once, so the token
    is the key rather than the user.
    """

    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="push_subscriptions"
    )
    token = models.CharField(max_length=512, unique=True)
    user_agent = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    failure_count = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"push {self.user_id}"
