"""Manager screen request and response shapes. Doc 04 §5.

Every route these describe is manager-only, which is also what carries BR-33 —
this is the only place money leaves the server.
"""

from rest_framework import serializers

from apps.accounts.serializers import AccountDetailSerializer, StatsSerializer
from apps.catalog.models import Department
from apps.orders.models import Channel, PositionStatus
from apps.picking.models import DiscrepancyStatus, DiscrepancyType


class AssignSerializer(serializers.Serializer):
    userId = serializers.IntegerField(allow_null=True)


class PrioritySerializer(serializers.Serializer):
    priority = serializers.CharField(max_length=16)


# --------------------------------------------------------------------------
# Response shapes — doc 02 §3.4
# --------------------------------------------------------------------------


class HoldingSerializer(serializers.Serializer):
    positionId = serializers.IntegerField()
    orderId = serializers.IntegerField()
    orderNumber = serializers.CharField()
    itemName = serializers.CharField()
    # BR-90: `key` identifies the product; brand and article are shown apart,
    # because the article on its own does not say which manufacturer's box the
    # picker is holding.
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    qtyRequired = serializers.IntegerField()
    qtyPicked = serializers.IntegerField()
    # Doc 05 §3.3: a position held over fifteen minutes highlights amber. That
    # is the manager's cue to ask what is wrong, and to force-release (BR-06).
    claimedAt = serializers.CharField(allow_null=True)


class DashboardPickerSerializer(AccountDetailSerializer):
    holding = HoldingSerializer(allow_null=True)


class DashboardOrdersSerializer(serializers.Serializer):
    active = serializers.IntegerField()
    completedToday = serializers.IntegerField()
    unassigned = serializers.IntegerField()


class DashboardIssuesSerializer(serializers.Serializer):
    open = serializers.IntegerField()
    forwarded = serializers.IntegerField()
    # Doc 05 §3.2: the sidebar badges each queue separately, because they are
    # two pages and a combined number tells a manager nothing about which one to
    # open.
    openNotFound = serializers.IntegerField()
    openInsufficient = serializers.IntegerField()


class DashboardOutboxSerializer(serializers.Serializer):
    """risk R-9: a stalling outbox is the only sign 1C has gone quiet."""

    pending = serializers.IntegerField()
    oldestPendingAt = serializers.CharField(allow_null=True)


class DashboardAttentionSerializer(serializers.Serializer):
    """Doc 05 §3.3's third region — work that is waiting on a manager.

    Counts only. Each one is a link to the screen that resolves it, and a
    dashboard polled every three seconds must not carry the lists themselves.
    """

    flawedAwaitingWriteOff = serializers.IntegerField()  # BR-56
    articlesWithoutBarcode = serializers.IntegerField()  # risk R-10, BR-61
    articlesUnreviewed = serializers.IntegerField()  # BR-36
    # BR-88, and this one is not a queue to empty — it is a number that should
    # stay near zero. A day of them means the scanner, the labels or the
    # catalogue is failing and somebody is working around it one call at a
    # time. Unwatched, that is how "we always just ring the manager" becomes
    # the process.
    manuallyCompletedToday = serializers.IntegerField()
    # BR-06. Open positions that pickers keep taking and putting back.
    #
    # Raised by the user, who asked whether releasing should be capped. It
    # should not — see `Position.release_count` — but the pattern is worth
    # seeing, and it is usually about the *item* rather than the person: one
    # that everybody drops is mislabelled, out of reach, or not where the
    # system says it is. Like `manuallyCompletedToday`, this is a number that
    # should stay at zero rather than a queue to empty.
    positionsRepeatedlyDropped = serializers.IntegerField()


class DashboardSerializer(serializers.Serializer):
    pickers = DashboardPickerSerializer(many=True)
    orders = DashboardOrdersSerializer()
    issues = DashboardIssuesSerializer()
    attention = DashboardAttentionSerializer()
    outbox = DashboardOutboxSerializer()


class PickerListSerializer(serializers.Serializer):
    pickers = AccountDetailSerializer(many=True)


class ShiftRowSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    clockedInAt = serializers.CharField()
    clockedOutAt = serializers.CharField(allow_null=True)


class RecentPositionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    orderNumber = serializers.CharField()
    itemName = serializers.CharField()
    qty = serializers.IntegerField()
    completedAt = serializers.CharField(allow_null=True)


class RaisedDiscrepancySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    type = serializers.ChoiceField(choices=DiscrepancyType.choices)
    status = serializers.ChoiceField(choices=DiscrepancyStatus.choices)
    orderNumber = serializers.CharField()
    itemName = serializers.CharField()
    qtyRequired = serializers.IntegerField()
    qtyFound = serializers.IntegerField()
    reportedAt = serializers.CharField()


class PickerTimingSerializer(serializers.Serializer):
    """Doc 01 §14: time per position, one of the signals that means something."""

    medianSeconds = serializers.IntegerField(allow_null=True)
    fastestSeconds = serializers.IntegerField(allow_null=True)
    sample = serializers.IntegerField()


class ReleasedPositionSerializer(serializers.Serializer):
    """Exactly `Position.summary()`, which carries no `claimedAt`.

    `HoldingSerializer` is the same shape plus that field, added by
    `held_positions_for` for the dashboard's fifteen-minute highlight. Reusing
    it here would put a key in the generated TypeScript that this response never
    sends, and a field nothing fills is a field that drifts.
    """

    positionId = serializers.IntegerField()
    orderId = serializers.IntegerField()
    orderNumber = serializers.CharField()
    itemName = serializers.CharField()
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    qtyRequired = serializers.IntegerField()
    qtyPicked = serializers.IntegerField()


class PickerUpdatedSerializer(AccountDetailSerializer):
    """What `PATCH /manager/pickers/:id` answers. BR-86.

    Its own shape rather than `PickerDetailSerializer`, which describes the GET
    and promises shifts, recent positions and timing that this response has
    never sent.

    `releasedPosition` is the item deactivation handed back, and null every
    other time. It is on the response because those units may be on a trolley
    belonging to somebody who has just gone home — the manager should be told,
    not left to notice the row reappear in a queue.
    """

    releasedPosition = ReleasedPositionSerializer(allow_null=True)


class PickerDetailSerializer(AccountDetailSerializer):
    shifts = ShiftRowSerializer(many=True)
    recentPositions = RecentPositionSerializer(many=True)
    # Doc 05 §3.7 frames this view around **discrepancy frequency and time per
    # position**, not a mis-pick rate — which reads zero by construction
    # (BR-03) and would be misleading to put on a screen.
    discrepancies = RaisedDiscrepancySerializer(many=True)
    discrepancyStats = StatsSerializer()
    timing = PickerTimingSerializer()


class ManagerOrderSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    orderNumber = serializers.CharField()
    docYear = serializers.IntegerField()
    customerName = serializers.CharField()
    customerCode = serializers.CharField(allow_null=True)
    channel = serializers.CharField()
    driverName = serializers.CharField(allow_null=True)
    salesAgent = serializers.CharField(allow_null=True)
    priority = serializers.CharField()
    status = serializers.CharField()
    isDeleted = serializers.BooleanField()
    receivedAt = serializers.CharField()
    completedAt = serializers.CharField(allow_null=True)
    assignedTo = serializers.CharField(allow_null=True)
    assignedToId = serializers.IntegerField(allow_null=True)
    groupKey = serializers.CharField(allow_null=True)
    # BR-11: every order in this one's group, so the manager can see through the
    # grouping. Length 1 means the order is not really grouped with anything.
    groupOrderNumbers = serializers.ListField(child=serializers.CharField())
    comment = serializers.CharField(allow_null=True)
    # BR-12: the teams this order needs. The assign control offers only pickers
    # who could actually take it, rather than letting the server refuse the
    # choice afterwards.
    departments = serializers.ListField(
        child=serializers.ChoiceField(choices=Department.choices)
    )
    # Doc 05 §3.4: the manager's progress column counts the whole order, not one
    # team's share of it.
    positionsTotal = serializers.IntegerField()
    positionsCompleted = serializers.IntegerField()


class ManagerOrderListSerializer(serializers.Serializer):
    # Rows matching before the page cap. The list is capped, and a cap that
    # does not say so reads as the end of the record — see `PAGE_LIMIT`.
    total = serializers.IntegerField()
    orders = ManagerOrderSerializer(many=True)


class AssignResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    assignedToId = serializers.IntegerField(allow_null=True)


class PriorityResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    priority = serializers.CharField()


class ForceReleaseResponseSerializer(serializers.Serializer):
    positionId = serializers.IntegerField()
    status = serializers.CharField()


class ManualCompleteRequestSerializer(serializers.Serializer):
    """BR-88. The reason is mandatory and the database enforces it too.

    `allow_blank` so an empty one reaches the service and comes back as
    `COMMENT_REQUIRED` rather than DRF's generic `VALIDATION_ERROR` — the same
    shape BR-16's forward and BR-56's write-off already use, and the code the
    screens have a designed state for.
    """

    comment = serializers.CharField(max_length=2000, allow_blank=True)


class ManualCompleteResponseSerializer(serializers.Serializer):
    positionId = serializers.IntegerField()
    status = serializers.ChoiceField(choices=PositionStatus.choices)
    qtyPicked = serializers.IntegerField()
    qtyRequired = serializers.IntegerField()
    manuallyCompletedBy = serializers.CharField()
    manuallyCompletedAt = serializers.CharField()


class ReportTotalsSerializer(serializers.Serializer):
    """The bottom line, summed on the server. BR-43.

    On the server because doc 05 §3.10 requires these to reconcile against a 1C
    printout: a total added up in a browser eventually disagrees with the
    exported spreadsheet over the same data.
    """

    net = serializers.CharField()
    vat = serializers.CharField()


class RevenueRowSerializer(serializers.Serializer):
    """BR-43: post-discount, VAT-inclusive, VAT shown separately."""

    # An enum, not a bare CharField. `string` on the wire lets a screen key its
    # Georgian labels off the wrong set and still compile — doc 06 §4.5, which
    # is how `blocked_not_found` reached a manager untranslated.
    channel = serializers.ChoiceField(choices=Channel.choices)
    driverName = serializers.CharField(required=False)
    net = serializers.CharField()
    vat = serializers.CharField()


class MovementRowSerializer(serializers.Serializer):
    # BR-90: `key` so a screen can identity the product; brand and article
    # apart because that is what a manager reconciling against a 1C document
    # is looking at. The article number alone collides across manufacturers.
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    itemName = serializers.CharField()
    qtySent = serializers.IntegerField()
    qtyReturnedGood = serializers.IntegerField()
    qtyFlawed = serializers.IntegerField()


class ManuallyCompletedSerializer(serializers.Serializer):
    """BR-88: what left the warehouse on a manager's authority, not a scan."""

    positions = serializers.IntegerField()
    units = serializers.IntegerField()


class ReportSerializer(serializers.Serializer):
    """`from` is a Python keyword, so the field is declared under its wire name."""

    to = serializers.CharField()
    completedOrders = serializers.IntegerField()
    itemsSold = serializers.IntegerField()
    manuallyCompleted = ManuallyCompletedSerializer()
    revenueByChannel = RevenueRowSerializer(many=True)
    totals = ReportTotalsSerializer()
    movements = MovementRowSerializer(many=True)

    def get_fields(self):
        fields = super().get_fields()
        fields["from"] = serializers.CharField()
        return fields
