"""Customer returns and flawed goods. Doc 03 §8."""

from django.db import models
from django.db.models import Q


class FlawedSource(models.TextChoices):
    # BR-30: the distinction that decides whether stock is affected.
    CUSTOMER_RETURN = "customer_return", "მომხმარებლის დაბრუნება"
    SHELF_FOUND = "shelf_found", "თაროზე აღმოჩენილი"


class FlawedStatus(models.TextChoices):
    RECORDED = "recorded", "აღრიცხული"
    WRITTEN_OFF = "written_off", "ჩამოწერილი"
    # A manager looked at it and found nothing wrong. D-12 rules out every
    # *disposal* route other than write-off — vendor return, repair, discount
    # resale — but says nothing about a report that was simply mistaken. Bad
    # warehouse lighting and a scuff that looks like a crack will produce those,
    # and without this the only ways to clear one are to write off good stock or
    # to leave it in the register for ever.
    NOT_FLAWED = "not_flawed", "ვარგისია"


class FlawedItem(models.Model):
    """BR-29, BR-30, BR-56, BR-79.

    A `shelf_found` unit counted as sellable, so its write-off is signalled to
    1C (BR-57). A `customer_return` unit left stock when it sold, so nothing is
    deducted.
    """

    article = models.ForeignKey("catalog.Article", on_delete=models.PROTECT)
    item_name = models.CharField(max_length=512)
    source = models.CharField(max_length=24, choices=FlawedSource.choices)  # BR-30
    qty = models.PositiveIntegerField(default=1)

    reason = models.TextField()  # BR-29: mandatory
    photo = models.ImageField(upload_to="photos/%Y/%m/", null=True, blank=True)  # BR-29
    photo_deleted_at = models.DateTimeField(null=True, blank=True)  # BR-79

    reported_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    reported_at = models.DateTimeField(auto_now_add=True)
    # A report whose response was lost cannot land twice when the client retries.
    client_uuid = models.UUIDField(null=True, blank=True, unique=True)

    status = models.CharField(
        max_length=16, choices=FlawedStatus.choices, default=FlawedStatus.RECORDED
    )
    manager_comment = models.TextField(null=True, blank=True)
    written_off_at = models.DateTimeField(null=True, blank=True)
    # Their own columns rather than shared with the write-off stamps. BR-31 wants
    # who and when on every status change, and reusing `written_off_by` would
    # make an audit read as though somebody wrote off stock they never did.
    dismissed_at = models.DateTimeField(null=True, blank=True)
    dismissed_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )

    written_off_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        constraints = [
            # BR-56: a write-off carries the manager's comment.
            models.CheckConstraint(
                condition=~Q(status="written_off") | Q(manager_comment__isnull=False),
                name="ck_flawed_writeoff_has_comment",
            ),
            # A dismissal too. Once an item leaves the register, the comment is
            # the only surviving record of why — and "somebody decided it was
            # fine" with no reason is worse than useless in an audit.
            models.CheckConstraint(
                condition=~Q(status="not_flawed") | Q(manager_comment__isnull=False),
                name="ck_flawed_dismissal_has_comment",
            ),
        ]
        indexes = [models.Index(fields=["status", "reported_at"], name="ix_flawed_register")]

    def __str__(self) -> str:
        return f"flawed {self.qty} x {self.article_id} ({self.source})"

    @property
    def photo_available(self) -> bool:
        """False once the BR-79 purge has run. The record outlives the photo."""
        return bool(self.photo) and self.photo_deleted_at is None


class GoodReturn(models.Model):
    """BR-25, BR-26.

    No order reference is required (BR-25): the scan identifies the product.
    """

    article = models.ForeignKey("catalog.Article", on_delete=models.PROTECT)
    item_name = models.CharField(max_length=512)
    qty = models.PositiveIntegerField(default=1)
    user = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    scanned_at = models.DateTimeField(auto_now_add=True)
    customer_name = models.CharField(max_length=255, null=True, blank=True)
    notes = models.TextField(null=True, blank=True)
    # A return whose response was lost cannot land twice when the client retries.
    client_uuid = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        indexes = [models.Index(fields=["scanned_at"], name="ix_good_return_time")]

    def __str__(self) -> str:
        return f"good return {self.qty} x {self.article_id}"
