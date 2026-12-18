"""Picking request shapes. Doc 04 §2, §3."""

from rest_framework import serializers

from apps.accounts.serializers import shift_summary, user_summary
from apps.common.timeutils import iso
from apps.picking.models import DiscrepancyType, ReturnReason
from apps.picking.services import held_summary, picker_stats


class ScanSerializer(serializers.Serializer):
    barcode = serializers.CharField(max_length=64)
    # doc 02 §9.1: a retry after a lost response must not count twice.
    clientUuid = serializers.UUIDField()


class InsufficientSerializer(serializers.Serializer):
    qtyFound = serializers.IntegerField(min_value=0)


class ForwardSerializer(serializers.Serializer):
    comment = serializers.CharField(max_length=2000, allow_blank=True)


def discrepancy_row(discrepancy, *, sent_to_onec_at: str | None = None) -> dict:
    """One row of either issue queue (doc 04 §5.3, doc 05 §3.5).

    `sentToOneCAt` is supplied by the caller rather than looked up here: it
    lives in the outbox, resolving it per row would be a query each on a page of
    300, and `picking` reaching into `integration` from a serialiser would put
    an import where doc 02 §4 does not want one.
    """
    position = discrepancy.position
    return {
        "id": discrepancy.id,
        "type": discrepancy.type,
        "status": discrepancy.status,
        "orderId": discrepancy.order_id,
        "orderNumber": discrepancy.order.doc_number,
        "customerName": discrepancy.order.customer_name,
        "positionId": position.id if position else None,
        # BR-90: brand and article separately, never the key that joins them.
        # `position.article_id` is `JAPKO~1234` — a primary key, and it was
        # going out in a field the screen prints as an article number.
        "brand": position.article.brand if position else None,
        "article": position.article.article if position else None,
        "itemName": position.line_name if position else None,
        "qtyRequired": discrepancy.qty_required,
        "qtyFound": discrepancy.qty_found,
        "reportedBy": discrepancy.reported_by.full_name,
        "reportedAt": iso(discrepancy.reported_at),
        "managerComment": discrepancy.manager_comment,
        "forwardedAt": iso(discrepancy.forwarded_at),
        "forwardCount": discrepancy.forward_count,  # BR-87
        "resolvedAt": iso(discrepancy.resolved_at),
        "resolvedBySource": discrepancy.resolved_by_source,
        # Doc 05 §3.5. Null while the event is still queued: 1C has not accepted it, so
        # forwarding and 1C actually knowing are two different moments, and a
        # manager who assumes otherwise waits for an operator who has seen
        # nothing.
        "sentToOneCAt": sent_to_onec_at,
    }


def return_task_row(task) -> dict:
    """One row of the return-to-shelf list.

    The order is **nullable**, and reading through it without checking would
    crash the whole list: a customer's good return (BR-26) arrives at the
    counter with no order behind it, unlike the other three reasons, which are
    all 1C changing an order it had already sent us.
    """
    return {
        "id": task.id,
        "orderId": task.order_id,
        "orderNumber": task.order.doc_number if task.order_id else None,
        "customerName": task.order.customer_name if task.order_id else None,
        # BR-90, and this one is on a picker's screen rather than a manager's:
        # the return-to-shelf list printed the composite key where every other
        # picker screen shows the brand above the number.
        "brand": task.article.brand,
        "article": task.article.article,
        "itemName": task.item_name,
        "qty": task.qty,
        "reason": task.reason,
        "status": task.status,
        "createdAt": iso(task.created_at),
    }


# --------------------------------------------------------------------------
# Response shapes — doc 02 §3.4
# --------------------------------------------------------------------------


class ClaimResponseSerializer(serializers.Serializer):
    positionId = serializers.IntegerField()
    status = serializers.CharField()
    qtyRequired = serializers.IntegerField()
    qtyPicked = serializers.IntegerField()


class ReleaseResponseSerializer(serializers.Serializer):
    positionId = serializers.IntegerField()
    status = serializers.CharField()


class ScanResponseSerializer(serializers.Serializer):
    accepted = serializers.BooleanField()
    multiplier = serializers.IntegerField()  # BR-39, as applied
    qtyPicked = serializers.IntegerField()
    qtyRequired = serializers.IntegerField()
    positionStatus = serializers.CharField()
    orderCompleted = serializers.BooleanField()  # BR-05, BR-48


class DiscrepancyReportSerializer(serializers.Serializer):
    positionStatus = serializers.CharField()
    # BR-75: how many units the picker must put back on the shelf.
    scansVoided = serializers.IntegerField()
    issueId = serializers.IntegerField()
    message = serializers.CharField()
    pickerReleased = serializers.BooleanField()


class ReturnTaskSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    # All null for a customer's good return, which has no order behind it.
    orderId = serializers.IntegerField(allow_null=True)
    orderNumber = serializers.CharField(allow_null=True)
    customerName = serializers.CharField(allow_null=True)
    brand = serializers.CharField()  # BR-90
    article = serializers.CharField()
    itemName = serializers.CharField()
    qty = serializers.IntegerField()
    # A `ChoiceField`, not a `CharField`.
    #
    # The picker's screen turns this into a Georgian sentence, and a bare
    # `CharField` becomes `string` in the generated types — which accepts any key
    # and renders whatever it is given. That is exactly how `qty_reduced` reached
    # a screen during this build, and how `blocked_not_found` reached a Georgian
    # manager's screen before it (doc 06 §4.5). As a union, a lookup that misses
    # a case fails the build instead.
    reason = serializers.ChoiceField(choices=ReturnReason.choices)
    status = serializers.CharField()
    createdAt = serializers.CharField()


class ReturnTaskListSerializer(serializers.Serializer):
    tasks = ReturnTaskSerializer(many=True)


class TaskCompletedSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.CharField()


class DiscrepancySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    type = serializers.ChoiceField(choices=DiscrepancyType.choices)
    status = serializers.CharField()
    orderId = serializers.IntegerField()
    orderNumber = serializers.CharField()
    customerName = serializers.CharField()
    positionId = serializers.IntegerField(allow_null=True)
    brand = serializers.CharField(allow_null=True)  # BR-90
    article = serializers.CharField(allow_null=True)
    itemName = serializers.CharField(allow_null=True)
    qtyRequired = serializers.IntegerField()
    qtyFound = serializers.IntegerField()
    reportedBy = serializers.CharField()
    reportedAt = serializers.CharField()
    managerComment = serializers.CharField(allow_null=True)
    forwardedAt = serializers.CharField(allow_null=True)
    forwardCount = serializers.IntegerField()  # BR-87
    resolvedAt = serializers.CharField(allow_null=True)
    resolvedBySource = serializers.CharField(allow_null=True)
    # Doc 05 §3.5: null means forwarded but still queued — 1C has not accepted the
    # event yet and the operator has seen nothing.
    sentToOneCAt = serializers.CharField(allow_null=True)


class DiscrepancyListSerializer(serializers.Serializer):
    # Rows matching before the page cap. The list is capped, and a cap that
    # does not say so reads as the end of the record — see `PAGE_LIMIT`.
    total = serializers.IntegerField()
    issues = DiscrepancySerializer(many=True)


def me_payload(user) -> dict:
    """Everything `GET /me` reports, composed in one place so the view stays thin.

    `/me` is polled every 3 seconds and is the single source of truth for the
    lock banner, so a manager's force-release reaches the picker's screen within
    one poll (doc 04 §6). It is assembled here rather than in `accounts` because
    two of its four fields are picking state, and `accounts` must not import
    `picking` — that would close the cycle accounts -> picking -> notifications
    -> accounts.
    """
    return {
        "user": user_summary(user),
        "shift": shift_summary(user.open_shift),
        "heldPosition": held_summary(user.held_position),  # BR-02
        "stats": picker_stats(user) if user.is_picker else {},  # BR-34
        "mustChangePassword": user.must_change_password,
    }


class MonthlyActivitySerializer(serializers.Serializer):
    """One calendar month of finished positions. BR-51."""

    # `"2026-08"`. A string rather than a date because it is a month, not a day,
    # and inventing the first of the month invites somebody to render it.
    month = serializers.CharField()
    completed = serializers.IntegerField()


class ActivitySerializer(serializers.Serializer):
    months = MonthlyActivitySerializer(many=True)
