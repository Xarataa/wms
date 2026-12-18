"""The 1C boundary: inbox and outbox. Doc 03 §9, doc 04 §7."""

from django.db import models
from django.db.models import Q


class InboxEvent(models.Model):
    """BR-64.

    The webhook handler inserts first. The raw payload is stored *before*
    processing, which makes a parsing bug diagnosable and replayable instead of
    lost — and "replayable" is load-bearing rather than a figure of speech.

    A stored key short-circuits a later delivery only when the earlier attempt
    **finished cleanly**. A row whose `error` is set, or whose `processed_at` is
    still NULL because the attempt never finished, is reprocessed instead. See
    `services.record_inbound`: reading any stored key as "already applied" is
    what turned a transient intake failure into a silently lost order.
    """

    idempotency_key = models.CharField(max_length=128, primary_key=True)
    event_type = models.CharField(max_length=48)
    payload = models.JSONField()
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(null=True, blank=True)
    # How many times 1C has delivered this message. The same column
    # `OutboxEvent` carries, for the same reason in the other direction: a
    # message failing for the fiftieth time is a different problem from one
    # failing for the first, and without a count the two are indistinguishable.
    attempts = models.PositiveIntegerField(default=1)

    class Meta:
        indexes = [
            models.Index(fields=["received_at"], name="ix_inbox_received"),
            # The operator's question after an outage: what came in and never
            # went through? Partial, because the answer is almost always empty.
            models.Index(
                fields=["received_at"],
                condition=Q(processed_at__isnull=True),
                name="ix_inbox_unprocessed",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} {self.idempotency_key}"


class OutboxEventType(models.TextChoices):
    ORDER_COMPLETED = "order_completed", "Order collected"
    STOCK_RETURN_GOOD = "stock_return_good", "Good return"
    STOCK_WRITE_OFF = "stock_write_off", "Write-off"
    DISCREPANCY_FORWARDED = "discrepancy_forwarded", "Forwarded discrepancy"  # BR-16


class OutboxEvent(models.Model):
    """BR-62, BR-64, BR-73.

    The WMS delivers these to 1C itself (`sync_1c`, BR-62): batches of at
    most 100, oldest first, to one 1C endpoint. 1C answers with the ids it
    accepted; anything else is sent again, from the same place and in the same
    order, until it is. Events survive 1C being unavailable because they are
    rows here, written in the transaction that caused them.

    BR-58 is a property of what goes into `payload`: pack multipliers are
    expanded before the event is written, so a box can never cross the boundary.
    """

    event_type = models.CharField(max_length=32, choices=OutboxEventType.choices)
    idempotency_key = models.CharField(max_length=128, unique=True)
    payload = models.JSONField()  # quantities in INDIVIDUAL UNITS — BR-58
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    # Failed deliveries of this row, and when the last one was tried. The head of
    # the queue's pair is what spaces retries out (BR-62's backoff): nothing
    # behind it may overtake it, so its clock is the queue's clock.
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.TextField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    # risk R-9: `flag_stalled_outbox` marks these so a manager alert is raised
    # once rather than every minute.
    stalled_alerted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["created_at"],
                condition=Q(delivered_at__isnull=True),
                name="ix_outbox_pending",
            )
        ]

    def __str__(self) -> str:
        return f"{self.event_type} {self.idempotency_key}"
