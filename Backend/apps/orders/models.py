"""Orders, positions, and scans. Doc 03 §6."""

from django.db import models
from django.db.models import F, Q

from apps.catalog.models import Department


class Channel(models.TextChoices):
    SHOP = "shop", "მაღაზია"
    DISTRIBUTOR = "distributor", "დისტრიბუცია"


class Priority(models.TextChoices):
    NORMAL = "normal", "ჩვეულებრივი"
    HIGH = "high", "მაღალი"
    URGENT = "urgent", "სასწრაფო"


class OrderStatus(models.TextChoices):
    ACTIVE = "active", "აქტიური"
    COMPLETED = "completed", "დასრულებული"


class PositionStatus(models.TextChoices):
    VACANT = "vacant", "Vacant"
    PENDING = "pending", "Pending"
    COMPLETED = "completed", "Completed"
    BLOCKED_NOT_FOUND = "blocked_not_found", "Blocked: not found"
    BLOCKED_SHORT = "blocked_short", "Blocked: insufficient"
    RETURN_TO_SHELF = "return_to_shelf", "Return to shelf"
    RETURNED = "returned", "Returned"


class Order(models.Model):
    """BR-07, BR-08, BR-10, BR-68, BR-74, BR-77."""

    doc_year = models.IntegerField()  # BR-68
    doc_number = models.CharField(max_length=32)  # BR-68: resets yearly
    external_guid = models.CharField(max_length=64, null=True, blank=True, unique=True)

    customer_code = models.CharField(max_length=64, null=True, blank=True)
    customer_name = models.CharField(max_length=255)  # BR-38: shown to pickers
    channel = models.CharField(max_length=16, choices=Channel.choices)
    driver_name = models.CharField(max_length=255, null=True, blank=True)
    sales_agent = models.CharField(max_length=255, null=True, blank=True)
    order_comment = models.TextField(null=True, blank=True)  # BR-41: displayed, never parsed

    order_date = models.DateField()
    # BR-50: computed once at intake and stored. Deriving it later from a UTC
    # timestamp puts an order placed at 02:00 Tbilisi into the previous day.
    business_date = models.DateField()
    # BR-10/BR-11: "<customer_code>|<business_date>" for distributor orders,
    # NULL for shop orders — which is exactly why shop orders never group (BR-09).
    group_key = models.CharField(max_length=128, null=True, blank=True, db_index=True)

    priority = models.CharField(
        max_length=16, choices=Priority.choices, default=Priority.NORMAL
    )  # BR-08: from the manager, never from 1C
    status = models.CharField(
        max_length=16, choices=OrderStatus.choices, default=OrderStatus.ACTIVE
    )
    assigned_to = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_orders",
    )  # BR-74
    assigned_at = models.DateTimeField(null=True, blank=True)

    received_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    # How many times this order has been collected. BR-05 completion reverses —
    # 1C appends to a finished order, `5/5` becomes `5/9`, and the picker
    # finishes it again — so an order really can complete more than once, and
    # each time is a separate signal 1C has to receive.
    #
    # It is in the outbox idempotency key, which is why it is stored rather than
    # derived: keyed on the order id alone, the second completion collided with
    # the first and was silently dropped, so the truck left with 1C never told.
    # The same shape `Discrepancy.forward_count` carries for BR-87.
    completion_count = models.PositiveIntegerField(default=0)
    last_1c_update_at = models.DateTimeField(null=True, blank=True)
    # BR-63: soft delete, because deletion still creates return-to-shelf tasks
    # that reference the order.
    is_deleted = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # BR-68: doc_number alone repeats every year.
            models.UniqueConstraint(
                fields=["doc_year", "doc_number"], name="uniq_order_year_number"
            ),
            # BR-07: a distributor order names a driver.
            models.CheckConstraint(
                condition=(
                    Q(channel="shop")
                    | Q(channel="distributor", driver_name__isnull=False)
                ),
                name="ck_order_distributor_has_driver",
            ),
        ]
        indexes = [
            models.Index(fields=["status"], condition=Q(is_deleted=False), name="ix_order_active"),
            models.Index(fields=["priority", "received_at"], name="ix_order_sort"),  # BR-71
        ]

    def __str__(self) -> str:
        return f"{self.doc_year}/{self.doc_number}"

    @property
    def order_number(self) -> str:
        return self.doc_number


class Position(models.Model):
    """The most important model in the system. BR-01, BR-02, BR-40, BR-42, BR-45."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="positions")
    article = models.ForeignKey("catalog.Article", on_delete=models.PROTECT)
    line_name = models.CharField(max_length=512)  # 1C name at intake, display only
    # Copied onto the position at intake: reclassifying an article later must
    # not silently move work already sitting in a queue.
    department = models.CharField(max_length=16, choices=Department.choices)

    qty_required = models.PositiveIntegerField()
    qty_picked = models.PositiveIntegerField(default=0)

    status = models.CharField(
        max_length=24, choices=PositionStatus.choices, default=PositionStatus.VACANT
    )
    holder = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="held_positions",
    )
    claimed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    # How many times a picker has taken this position and put it back (BR-06).
    #
    # Raised by the user, who asked whether releasing should be rate-limited to
    # stop it being abused. It should not: releasing earns a picker nothing —
    # BR-51 counts positions *finished* — they can only hold one at a time, and
    # a picker cannot clock out while holding one (BR-04), so a cap could leave
    # somebody unable to finish, unable to release and unable to go home.
    #
    # The behaviour actually worth seeing is avoidance, and a limit does not
    # catch it: the item name and quantity are on the row before anyone claims
    # it, so a picker dodging a 200-litre drum simply never claims it and never
    # hits a cap. What a count does catch is the *item* everybody drops — which
    # usually means it is mislabelled, unreachable, or not where the system
    # thinks it is. That is a warehouse problem with a fix, rather than a person
    # to blame.
    #
    # A manager's force-release (BR-06) deliberately does not count here: that
    # is somebody taking a position away, not a picker abandoning it, and the
    # dashboard already surfaces a position held too long.
    release_count = models.PositiveIntegerField(default=0)

    # BR-88: completed on a manager's authority instead of by scanning.
    #
    # BR-03 is unchanged and this does not weaken it: no quantity is typed
    # anywhere, the picker's app has no such control, and the quantity recorded
    # is always the quantity the order required. It exists for one case — the
    # units are at the shelf but the code will not read, and neither "not found"
    # nor "short" is true. Those two are already reportable without scanning.
    #
    # Three columns rather than a flag, because the question asked afterwards is
    # never "was it manual" but "who decided this, when, and why".
    manually_completed_at = models.DateTimeField(null=True, blank=True)
    manually_completed_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="manually_completed_positions",
    )
    manual_reason = models.TextField(null=True, blank=True)

    # BR-42: price snapshot at intake. Later 1C changes never alter an issued report.
    unit_price_gross = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    discount = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    amount_net = models.DecimalField(max_digits=14, decimal_places=4, default=0)

    class Meta:
        constraints = [
            # BR-45: one article per order. A duplicate in a payload fails
            # loudly instead of producing an ambiguous diff.
            models.UniqueConstraint(
                fields=["order", "article"], name="uniq_position_order_article"
            ),
            # BR-02: one pending position per picker. Enforced by the database,
            # so no service code can violate it.
            models.UniqueConstraint(
                fields=["holder"],
                condition=Q(status="pending"),
                name="uniq_one_pending_position_per_picker",
            ),
            # BR-40: over-picking cannot be persisted, even by a defective service.
            models.CheckConstraint(
                condition=Q(qty_picked__lte=F("qty_required")),
                name="ck_position_not_overpicked",
            ),
            models.CheckConstraint(
                condition=Q(qty_required__gt=0), name="ck_position_qty_required_positive"
            ),
            models.CheckConstraint(
                condition=~Q(status="pending") | Q(holder__isnull=False),
                name="ck_position_pending_has_holder",
            ),
            # BR-88: the reason is the whole point. A manual completion with no
            # explanation is indistinguishable from a scanned one a year later,
            # which is when somebody asks why the count was what it was.
            models.CheckConstraint(
                condition=Q(manually_completed_at__isnull=True)
                | Q(manual_reason__isnull=False),
                name="ck_position_manual_completion_has_reason",
            ),
        ]
        indexes = [
            models.Index(
                fields=["department", "status"],
                condition=Q(status="vacant"),
                name="ix_position_queue",
            ),
            models.Index(fields=["holder"], name="ix_position_holder"),
        ]

    def __str__(self) -> str:
        return f"{self.order_id}:{self.article_id} {self.qty_picked}/{self.qty_required}"

    def visible_to_team(self, team: str) -> bool:
        """BR-12: `both` routes to either team."""
        return self.department in (team, Department.BOTH)

    def summary(self) -> dict:
        """The lock-banner shape, shown by `GET /me` and by every BR-02
        and BR-04 rejection.

        It lives on the model rather than in `picking.services` so that
        `accounts` can describe a held position — which it reaches through the
        `held_positions` reverse relation — without importing `picking`. That
        import would close the cycle accounts -> picking -> notifications ->
        accounts. Shaping data is not a decision, so this stays inside doc 02
        §4's rule that models hold data, not rules.
        """
        return {
            "positionId": self.pk,
            "orderId": self.order_id,
            "orderNumber": self.order.doc_number,
            "itemName": self.line_name,
            "key": self.article_id,
            "article": self.article.article,  # BR-90: the part number, shown apart
            "brand": self.article.brand,
            "qtyRequired": self.qty_required,
            "qtyPicked": self.qty_picked,
        }


class Scan(models.Model):
    """BR-03, BR-31, BR-39, BR-72, BR-75.

    Scans are never deleted. BR-75 voiding sets `voided_at` and resets
    `Position.qty_picked` to zero, because "the picker scanned five and then
    reported a shortage" is exactly what a manager needs to reconstruct later.
    """

    position = models.ForeignKey(Position, on_delete=models.CASCADE, related_name="scans")
    user = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="scans")
    barcode = models.CharField(max_length=64)
    # BR-39: stored as applied. Correcting the catalog afterward leaves history
    # showing what actually happened.
    multiplier = models.PositiveIntegerField()
    qty_after = models.PositiveIntegerField()
    # A scan whose response was lost cannot count twice when the client retries.
    client_uuid = models.UUIDField(unique=True)
    # BR-51: this is the scan that brought the position up to its required
    # quantity, so this is the picker who finished it. `Position.holder` is
    # cleared on completion and cannot answer it.
    #
    # **Stamped rather than re-derived.** Every KPI query used to ask
    # `qty_after == position.qty_required`, comparing a number frozen on this
    # row against one 1C can still move: reduce a line on a finished order and
    # the completing scan stops matching, so the picker silently loses credit
    # for a position they did finish — on their own profile, on the manager's
    # dashboard, and in a month already past. A fact about what happened cannot
    # hang on a column that keeps changing.
    #
    # It also survives BR-05 reversal properly. A position that completes,
    # reopens because 1C added work, and completes again leaves two stamped
    # scans, and both pickers keep the position they each finished.
    completes_position = models.BooleanField(default=False)
    scanned_at = models.DateTimeField(auto_now_add=True)
    voided_at = models.DateTimeField(null=True, blank=True)  # BR-75
    voided_reason = models.CharField(max_length=32, null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["position"], name="ix_scan_position"),
            models.Index(fields=["user", "scanned_at"], name="ix_scan_user_time"),
            # BR-51's question — which positions did this picker finish, in this
            # window — asked of the manager's dashboard every three seconds.
            # Partial, because one scan in a position of twelve is a completing
            # one and the index only has to carry those.
            models.Index(
                fields=["user", "scanned_at"],
                condition=Q(completes_position=True),
                name="ix_scan_completions",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.barcode} x{self.multiplier} -> {self.qty_after}"
