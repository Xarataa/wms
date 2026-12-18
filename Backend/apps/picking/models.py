"""Picking exceptions: discrepancies and return-to-shelf tasks. Doc 03 §7."""

from django.db import models
from django.db.models import Q


class DiscrepancyType(models.TextChoices):
    NOT_FOUND = "not_found", "ვერ მოიძებნა"
    INSUFFICIENT_QTY = "insufficient_qty", "არასაკმარისი რაოდენობა"


class DiscrepancyStatus(models.TextChoices):
    OPEN = "open", "ღია"
    FORWARDED = "forwarded", "გადაგზავნილი"
    RESOLVED = "resolved", "დახურული"


class ReturnTaskStatus(models.TextChoices):
    """BR-19. Two states, declared rather than typed as bare strings.

    Every other status in the schema is a `TextChoices` and this one was a plain
    `CharField` defaulting to `"pending"`. `orders/serializers.py` sets out why
    that matters beyond tidiness: a bare `CharField` generates as `string` in the
    frontend's types, so a screen keying its labels off the wrong values compiles
    cleanly and renders a raw identifier to a Georgian picker — which this
    codebase has shipped once already.
    """

    PENDING = "pending", "დასაბრუნებელი"
    DONE = "done", "დაბრუნებულია"


class ReturnReason(models.TextChoices):
    LINE_REMOVED = "line_removed", "ხაზი წაიშალა"
    QTY_REDUCED = "qty_reduced", "რაოდენობა შემცირდა"
    ORDER_DELETED = "order_deleted", "შეკვეთა წაიშალა"
    # Raised by the user: a customer hands back a sellable bottle and somebody
    # has to physically put it on a shelf. The other three are 1C changing its
    # mind after the work was done; this one starts at the counter and has no
    # order behind it at all.
    GOOD_RETURN = "good_return", "კლიენტის დაბრუნება"
    # BR-93. A manager looks at a flawed report and finds the unit fine — but
    # the picker who reported it had already taken it off the shelf, so it is
    # standing wherever damaged goods are kept with nothing telling anybody to
    # carry it back. Clearing the register was only half the job.
    #
    # **Two values for one physical chore**, and the split is BR-93's second
    # half. The picker is told the same sentence for both; what differs is 1C.
    # A cleared **customer return** is sellable stock 1C does not know it has,
    # so shelving it credits 1C exactly as a good return does (BR-26). A
    # cleared **shelf-found** unit never left 1C's count — the deduction happens
    # on write-off (BR-57), and this one was never written off — so there is
    # nothing to give back.
    #
    # The source is known only where the manager decides, so the decision is
    # made there and carried here as data. Reading it back at shelving time
    # would mean `picking` importing `returns`, and `returns` already imports
    # this module — the cycle the whole app layout exists to avoid.
    NOT_FLAWED_RETURN = "not_flawed_return", "ვარგისია — კლიენტის დაბრუნება"
    NOT_FLAWED_SHELF = "not_flawed_shelf", "ვარგისია — თაროზე აღმოჩენილი"


class Discrepancy(models.Model):
    """BR-15 to BR-18, BR-76, BR-87.

    `type` drives the two separate manager pages the business asked for.
    BR-17 auto-resolution sets `resolved_by_source = "1c_update"` when the
    matching order update arrives; a manager never closes one by hand.
    """

    position = models.ForeignKey(
        "orders.Position", on_delete=models.CASCADE, related_name="discrepancies"
    )
    order = models.ForeignKey(
        "orders.Order", on_delete=models.CASCADE, related_name="discrepancies"
    )
    type = models.CharField(max_length=24, choices=DiscrepancyType.choices)

    reported_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    reported_at = models.DateTimeField(auto_now_add=True)
    qty_required = models.PositiveIntegerField()
    qty_found = models.PositiveIntegerField(default=0)

    status = models.CharField(
        max_length=16, choices=DiscrepancyStatus.choices, default=DiscrepancyStatus.OPEN
    )
    manager_comment = models.TextField(null=True, blank=True)
    forwarded_at = models.DateTimeField(null=True, blank=True)
    forwarded_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # BR-87: increments on each forward and feeds the idempotency key, so
    # forwarding again after an edited comment produces a distinct event
    # instead of a silent duplicate.
    forward_count = models.PositiveIntegerField(default=0)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by_source = models.CharField(max_length=16, null=True, blank=True)

    class Meta:
        constraints = [
            # BR-16: forwarding requires a comment.
            models.CheckConstraint(
                condition=~Q(status="forwarded") | Q(manager_comment__isnull=False),
                name="ck_discrepancy_forwarded_has_comment",
            ),
        ]
        indexes = [models.Index(fields=["type", "status"], name="ix_discrepancy_queue")]

    def __str__(self) -> str:
        return f"{self.type} on {self.position_id}"


class ReturnToShelfTask(models.Model):
    """BR-19, BR-49.

    No department field and no team filter, because BR-49 opens these to any
    picker. They need no scan (BR-19).
    """

    # Null for a customer's good return (BR-26), which arrives at the counter
    # with no order behind it. The other reasons all come from 1C changing an
    # order that had already been picked.
    order = models.ForeignKey(
        "orders.Order",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="return_tasks",
    )
    position = models.ForeignKey(
        "orders.Position", null=True, blank=True, on_delete=models.SET_NULL
    )
    article = models.ForeignKey("catalog.Article", on_delete=models.PROTECT)
    item_name = models.CharField(max_length=512)
    qty = models.PositiveIntegerField()
    reason = models.CharField(max_length=24, choices=ReturnReason.choices)
    status = models.CharField(
        max_length=16, choices=ReturnTaskStatus.choices, default=ReturnTaskStatus.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    returned_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    returned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["status"], condition=Q(status="pending"), name="ix_rts_pending")
        ]

    def __str__(self) -> str:
        return f"return {self.qty} x {self.article_id}"
