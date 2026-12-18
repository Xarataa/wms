"""Order and position response shapes. Doc 04 §2.

**BR-33 is enforced here, in the serialiser, not in the client**: money leaves
the server only for a manager.
"""

from django.db.models import Exists, OuterRef
from rest_framework import serializers

from apps.catalog.models import Barcode, Department
from apps.common.timeutils import iso
from apps.orders import services
from apps.orders.models import Channel, OrderStatus, Position, PositionStatus, Priority
from apps.orders.services import group_order_numbers


def order_card(order, *, user, group_numbers: list[str] | None = None) -> dict:
    """One row of the picker's order list (doc 04 §2).

    `myPositions` counts only this picker's team share (BR-47/BR-48), while
    `otherDepartmentItems` is the hint that the order is not finished just
    because their part is.
    """
    return {
        "id": order.id,
        "orderNumber": order.doc_number,
        "docYear": order.doc_year,
        "customerName": order.customer_name,  # BR-38: the name, never the code
        "channel": order.channel,
        "driverName": order.driver_name,
        "priority": order.priority,
        "status": order.status,
        "receivedAt": iso(order.received_at),
        "comment": order.order_comment,  # BR-41: display only
        "myPositions": getattr(order, "my_total", 0),
        "myCompleted": getattr(order, "my_done", 0),
        "otherDepartmentItems": getattr(order, "other_dept", 0),
        # The whole order. BR-48's counter is the team share, which is what the
        # default view shows; the all-items view shows these instead, because a
        # picker who has asked to see everything is not asking about their slice.
        "positionsTotal": getattr(order, "all_total", 0),
        "positionsCompleted": getattr(order, "all_done", 0),
        "groupKey": order.group_key,  # BR-10/BR-11
        # Resolved for the whole page by `group_order_numbers_map` when the
        # caller has one; falling back keeps single-card callers working.
        "groupOrderNumbers": (
            group_numbers if group_numbers is not None else group_order_numbers(order)
        ),
        "assignedTo": order.assigned_to.full_name if order.assigned_to_id else None,
    }


def position_row(
    position: Position, *, user, read_only: bool = False, holds_another: bool = False
) -> dict:
    """One position, with `claimable` decided by the server.

    `view=all` is read-only (BR-55), so the server marks every position
    unclaimable rather than trusting the client to grey out a button.

    `holds_another` is **BR-02**, and it belongs here for the same reason. A
    picker already holding a position may claim nothing else, and until this
    existed the server said `claimable: true` on every vacant position in their
    own department while they were mid-pick. `claim_position` refused, so no
    rule was ever broken — but the picker got a live Start button that answered
    with an error, which reads as a broken app rather than as the rule that the
    lock banner is on screen explaining at that very moment.

    Callers holding a bare position default this to false, which matches the old
    behaviour; `order_detail` resolves it once per request rather than once per
    row.
    """
    holder = position.holder
    # BR-12 and BR-13 from the one place that owns the rule.
    mine = services.pickable_by(position.department, position.order, user)
    # BR-61. `Article.has_barcodes` costs a query per position, so `order_detail`
    # annotates the answer onto the queryset; the property remains the fallback
    # for callers holding a bare position.
    has_barcodes = getattr(position, "article_has_barcodes", None)
    if has_barcodes is None:
        has_barcodes = position.article.has_barcodes
    if not has_barcodes and position.article.replaced_by_id:
        # BR-89: the annotation asks about this article's own barcodes, and a
        # renumbered product's went with the number that replaced it. Greying
        # the row out would tell a picker a position is unpickable when it is
        # not. Only reached for a renumbered article, which is rare.
        from apps.catalog.services import has_scannable_barcode

        has_barcodes = has_scannable_barcode(position.article_id)

    claimable = (
        not read_only
        and mine
        and has_barcodes
        and not holds_another  # BR-02
        and position.status == PositionStatus.VACANT
        and not position.order.is_deleted
        # BR-13 is inside `mine` now, so an assigned order's positions are not
        # merely unclaimable to a colleague — they are not their work at all.
    )

    return {
        "id": position.id,
        # BR-90: `key` identifies the product and is what a route takes back;
        # brand and article are shown apart, because a picker reading a shelf
        # label reads them apart and the article alone names two products.
        "key": position.article_id,
        "brand": position.article.brand,
        "article": position.article.article,
        "itemName": position.line_name,
        "department": position.department,
        "qtyRequired": position.qty_required,
        "qtyPicked": position.qty_picked,
        "status": position.status,
        "claimable": claimable,
        # BR-01: a held position stays visible, labelled with the holder's name.
        "holderName": holder.full_name if holder else None,
        "hasBarcodes": has_barcodes,
        # BR-88. A completed position that nobody scanned looks exactly like one
        # that was scanned unless the row says so, which is the whole reason the
        # override is safe to have.
        "manuallyCompletedBy": (
            position.manually_completed_by.full_name
            if position.manually_completed_by_id
            else None
        ),
        "manuallyCompletedAt": iso(position.manually_completed_at),
        "manualReason": position.manual_reason,
        # How many times a picker has taken this and put it back (BR-06).
        #
        # **Rendered by the manager's screens only.** A picker seeing that four
        # colleagues have already abandoned an item learns that it is somebody
        # else's problem, which is the behaviour the number exists to find. It
        # is not sensitive enough to warrant a second serialiser — the picker
        # app simply does not draw it.
        "releaseCount": position.release_count,
    }


def order_detail(order, *, user, read_only: bool = False) -> dict:
    """One order and the positions in it, for a picker.

    **BR-47: a picker sees their team's positions, and a count of the rest.**
    The default view therefore lists only the departments they pick for —
    theirs, plus anything routed to `both` (BR-12) — and reports the others as a
    number. Raised by the user, and it was a real gap: the list already filtered
    by team while this screen showed every row, so an oils picker opened an
    order and found parts items in it that they could not act on and had not
    asked to see.

    The all-items view (BR-55) lists everything, because that is what it is for.
    It stays read-only regardless.
    """
    positions = (
        order.positions.select_related(
            "article", "holder", "order", "order__assigned_to", "manually_completed_by"
        )
        .annotate(
            article_has_barcodes=Exists(
                Barcode.objects.filter(article_id=OuterRef("article_id"))
            )
        )
        .order_by("id")
    )

    visible = list(positions)
    other_department = 0
    if not read_only and user.team:
        # BR-47, and now BR-13's other half: an order assigned to somebody else
        # shows a colleague only what falls outside the assignee's reach. The
        # rest is counted with the other departments rather than listed as
        # locked — it is not work this picker is waiting on, it is work that
        # belongs to a named person.
        own = [p for p in visible if services.pickable_by(p.department, order, user)]
        other_department = len(visible) - len(own)
        visible = own
    # BR-02, resolved once for the whole order rather than once per row. The
    # position they hold is `pending` rather than `vacant`, so it is already
    # excluded by the status check — this is about every *other* row.
    holds_another = user.held_position is not None
    return {
        "id": order.id,
        "orderNumber": order.doc_number,
        "docYear": order.doc_year,
        "customerName": order.customer_name,
        "channel": order.channel,
        "driverName": order.driver_name,
        "priority": order.priority,
        "status": order.status,
        "comment": order.order_comment,
        "receivedAt": iso(order.received_at),
        "completedAt": iso(order.completed_at),
        "groupKey": order.group_key,
        "groupOrderNumbers": group_order_numbers(order),
        # BR-47's other half. BR-48 makes order completion depend on every
        # department, so a picker who has finished their own items still needs
        # to know the order is not ready to leave.
        "otherDepartmentItems": other_department,
        "positions": [
            position_row(p, user=user, read_only=read_only, holds_another=holds_another)
            for p in visible
        ],
    }


def manager_order_row(
    order, *, group_numbers: list[str] | None = None, departments: list[str] | None = None
) -> dict:
    """The manager's view of an order.

    It carries no money: the figures live on the report (doc 04 §5.6), which is
    computed from each position's price snapshot. What distinguishes this row is
    the operational detail a picker never sees — the customer *code* (BR-38
    gives them the name only), the sales agent, and whether the order has been
    deleted by 1C.
    """
    return {
        "id": order.id,
        "orderNumber": order.doc_number,
        "docYear": order.doc_year,
        "customerName": order.customer_name,
        "customerCode": order.customer_code,
        "channel": order.channel,
        "driverName": order.driver_name,
        "salesAgent": order.sales_agent,
        "priority": order.priority,
        "status": order.status,
        "isDeleted": order.is_deleted,
        "receivedAt": iso(order.received_at),
        "completedAt": iso(order.completed_at),
        "assignedTo": order.assigned_to.full_name if order.assigned_to_id else None,
        "assignedToId": order.assigned_to_id,
        "groupKey": order.group_key,
        # BR-10, BR-11. Every distributor order gets a group key, so `groupKey`
        # alone says nothing about whether the order is actually grouped *with*
        # anything — a chip driven by it appeared on all three orders in a
        # warehouse where none shared a group. This is the list the manager
        # needs to see through the presentation layer, and its length is what
        # decides whether a chip is warranted at all.
        "groupOrderNumbers": (
            group_numbers if group_numbers is not None else group_order_numbers(order)
        ),
        "comment": order.order_comment,
        # BR-12: which teams this order needs, so the assign control can offer
        # only the pickers who could take it. Resolved for the whole page by
        # `departments_map`; the fallback keeps single-row callers working.
        "departments": (
            departments
            if departments is not None
            else sorted({p.department for p in order.positions.all()})
        ),
        # Doc 05 §3.4 lists progress as a column. The manager sees the **whole**
        # order, not a team slice — unlike the picker's card, where `myPositions`
        # counts only their own share (BR-47, BR-48). A manager deciding whether
        # to reassign needs to know the order is 8 of 10, not that oils happens
        # to be finished.
        #
        # Annotated by the list view; the fallback keeps single-row callers
        # working, the same way `has_open_shift` does in `account_detail`.
        "positionsTotal": (
            order.positions_total
            if hasattr(order, "positions_total")
            else order.positions.count()
        ),
        "positionsCompleted": (
            order.positions_done
            if hasattr(order, "positions_done")
            else order.positions.filter(status=PositionStatus.COMPLETED).count()
        ),
    }


# --------------------------------------------------------------------------
# Response shapes — doc 02 §3.4
# --------------------------------------------------------------------------


class OrderCardSerializer(serializers.Serializer):
    """One card on the picker's order list.

    `channel`, `priority` and `status` are `ChoiceField`s rather than
    `CharField`s, and the difference is not cosmetic. A bare `CharField` becomes
    `string` in the generated TypeScript and accepts any key at all — which is
    how the manager app once keyed its status labels off the wrong enum
    entirely and compiled cleanly, putting raw identifiers on a Georgian
    manager's screen. As unions, the screen's lookups are `Record<Union, …>` and
    a missing case fails the build.

    `Priority` has **three** values, not the two the manager's control offers:
    `high` exists in the data and the picker's card has to render it.
    """

    id = serializers.IntegerField()
    orderNumber = serializers.CharField()
    docYear = serializers.IntegerField()
    customerName = serializers.CharField()  # BR-38: the name, never the code
    channel = serializers.ChoiceField(choices=Channel.choices)  # BR-07
    driverName = serializers.CharField(allow_null=True)
    priority = serializers.ChoiceField(choices=Priority.choices)  # BR-08, BR-71
    status = serializers.ChoiceField(choices=OrderStatus.choices)
    receivedAt = serializers.CharField()
    comment = serializers.CharField(allow_null=True)  # BR-41: display only
    myPositions = serializers.IntegerField()  # BR-47: this team's share
    myCompleted = serializers.IntegerField()
    otherDepartmentItems = serializers.IntegerField()
    # The whole order, for the all-items view (BR-55).
    positionsTotal = serializers.IntegerField()
    positionsCompleted = serializers.IntegerField()
    groupKey = serializers.CharField(allow_null=True)  # BR-10
    groupOrderNumbers = serializers.ListField(child=serializers.CharField())  # BR-11
    assignedTo = serializers.CharField(allow_null=True)


class OrderListSerializer(serializers.Serializer):
    orders = OrderCardSerializer(many=True)


class PositionRowSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    itemName = serializers.CharField()
    department = serializers.ChoiceField(choices=Department.choices)
    qtyRequired = serializers.IntegerField()
    qtyPicked = serializers.IntegerField()
    # Declared as choices, not a bare CharField.
    #
    # `CharField` here generated `status: string` in the frontend's types, which
    # accepts anything — so a screen that mapped `not_found` (a *discrepancy
    # type*) instead of `blocked_not_found` (a *position status*) compiled
    # cleanly and rendered the raw identifier to a Georgian manager. Choices make
    # drf-spectacular emit an enum, the enum becomes a union in TypeScript, and a
    # lookup that misses a case stops the build.
    status = serializers.ChoiceField(choices=PositionStatus.choices)
    # Decided by the server: BR-55 makes the all-items view read-only, and the
    # client is never trusted to grey out a button.
    claimable = serializers.BooleanField()
    holderName = serializers.CharField(allow_null=True)  # BR-01
    hasBarcodes = serializers.BooleanField()  # BR-61
    # BR-06, for the manager's screens. An item people keep dropping is usually
    # mislabelled, unreachable, or not where the system thinks it is.
    releaseCount = serializers.IntegerField()
    # BR-88: closed on a manager's authority rather than by scanning. Null on
    # every ordinary position, which is what makes the exception visible — a
    # completed line nobody scanned is otherwise indistinguishable from one
    # that was.
    manuallyCompletedBy = serializers.CharField(allow_null=True)
    manuallyCompletedAt = serializers.CharField(allow_null=True)
    manualReason = serializers.CharField(allow_null=True)


class OrderDetailSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    orderNumber = serializers.CharField()
    docYear = serializers.IntegerField()
    customerName = serializers.CharField()
    channel = serializers.CharField()
    driverName = serializers.CharField(allow_null=True)
    priority = serializers.CharField()
    status = serializers.CharField()
    comment = serializers.CharField(allow_null=True)
    receivedAt = serializers.CharField()
    completedAt = serializers.CharField(allow_null=True)
    groupKey = serializers.CharField(allow_null=True)
    groupOrderNumbers = serializers.ListField(child=serializers.CharField())
    # BR-47: how many items belong to the other department and are therefore not
    # in `positions`. Zero in the all-items view, which lists them instead.
    otherDepartmentItems = serializers.IntegerField()
    positions = PositionRowSerializer(many=True)


class StockItemSerializer(serializers.Serializer):
    # BR-90: `key` identifies the product; the two halves are sent apart because
    # that is how a card shows them and how a picker says them out loud.
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    itemName = serializers.CharField()
    # A `ChoiceField`, not a `CharField`: doc 06 §4.5. A bare `CharField`
    # generates as `string`, and a screen keying its labels off the wrong enum
    # then compiles cleanly — which has already happened once in this codebase.
    department = serializers.ChoiceField(choices=Department.choices)
    totalStock = serializers.IntegerField()  # BR-82, live from 1C
    reservedStock = serializers.IntegerField()
    availableStock = serializers.IntegerField()  # BR-22
    # BR-33: present only for managers. The serialiser decides, not the client.
    unitPrice = serializers.CharField(required=False)


class StockResponseSerializer(serializers.Serializer):
    # How many products match, before the page cap. The screen needs it to say
    # "50 of 412 — narrow your search" rather than presenting a truncated
    # library as the whole one.
    total = serializers.IntegerField()
    items = StockItemSerializer(many=True)
    stockAsOf = serializers.CharField()
