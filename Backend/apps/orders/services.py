"""Order rules. BR-05 to BR-13, BR-20, BR-38, BR-42 to BR-50, BR-63,
BR-68 to BR-71, BR-73, BR-74, BR-77, BR-81.

The range notation used to read `BR-68 to BR-81`, which swept in two rules this
module does not own: BR-72 is the scanner cooldown and lives on the client
(doc 02 §9.2), and BR-78 is referenced in doc 01's prose but has no row in its
rule table — doc 01 defines 83 rules, and BR-78 is not one of them.

Business rules live here and nowhere else (doc 02 §4).

The centre of this module is `apply_order_payload`: 1C sends the **full order**
on every update (BR-81), and the WMS diffs it against its own copy **by article**
(BR-60). Doc 01 Flow 6 is the table that function implements, line for line.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.db.models import (
    Case,
    Count,
    Exists,
    F,
    IntegerField,
    OuterRef,
    Q,
    Sum,
    When,
)

from apps.catalog.models import Article, Barcode, Department
from apps.catalog import services as catalog_services
from apps.catalog.services import upsert_article
from apps.common import audit
from apps.common.errors import WmsError
from apps.common.money import to_amount
from apps.common.timeutils import business_date, business_day_bounds, now
from apps.integration.onec import OneCOrder, OneCProduct
from apps.notifications import services as notify
from apps.notifications.models import NotificationType
from apps.orders.models import (
    Channel,
    Order,
    OrderStatus,
    Position,
    PositionStatus,
    Priority,
)

# `picking.models` only — never `picking.services`. The edge is one-directional
# and carries data, not behaviour: `picking.models` references `orders` by
# string FK and imports no Python from it, so this is an app-level dependency
# rather than an import cycle. `picking` acts on orders; orders never calls back
# into picking's rules.
from apps.picking.models import (
    Discrepancy,
    DiscrepancyStatus,
    ReturnReason,
    ReturnToShelfTask,
)

logger = logging.getLogger("wms.orders")

SHOP_AGENT_MARKER = "მაღაზია"  # BR-07

# Statuses that still represent work owed on the order. Everything else —
# completed, and the two return-to-shelf states — no longer blocks BR-05.
OUTSTANDING_STATUSES = [
    PositionStatus.VACANT,
    PositionStatus.PENDING,
    PositionStatus.BLOCKED_NOT_FOUND,
    PositionStatus.BLOCKED_SHORT,
]

# The two states a line reaches when 1C takes it off the order: units on their
# way back to the shelf, and units back on it.
#
# Neither is in `OUTSTANDING_STATUSES` and neither is `vacant`, which is exactly
# right while the line stays off the order — there is nothing to pick and
# nothing to wait for. It stops being right the moment 1C asks for the line
# again, and `_reopen_returned_line` is what notices.
GIVEN_UP_STATUSES = [
    PositionStatus.RETURN_TO_SHELF,
    PositionStatus.RETURNED,
]


# --------------------------------------------------------------------------
# Intake — Flow 1
# --------------------------------------------------------------------------


def detect_channel(sales_agent: str | None, driver_name: str | None) -> str:
    """BR-07: a driver name means distributor; `მაღაზია` with no driver means shop.

    The driver is checked first because it is the positive signal. Shop
    numbering is typed freely and carries no meaning, so nothing else is
    inferred from the document.
    """
    if driver_name:
        return Channel.DISTRIBUTOR
    if sales_agent and SHOP_AGENT_MARKER in sales_agent:
        return Channel.SHOP
    # Neither marker present. Shop is the safe reading: it never groups (BR-09)
    # and it does not assert a driver that the document did not name.
    return Channel.SHOP


def group_key_for(channel: str, customer_code: str | None, day) -> str | None:
    """BR-09, BR-10, BR-50.

    Distributor orders group by customer and Tbilisi calendar day. Shop orders
    return None, which is exactly why they never group.
    """
    if channel != Channel.DISTRIBUTOR or not customer_code:
        return None
    return f"{customer_code}|{day.isoformat()}"


def _product_from_line(line) -> OneCProduct:
    """What 1C told us about the product on this line. BR-59.

    `is_discontinued` is deliberately not set: an order line says nothing about
    whether a product is still sold, and `None` is how `upsert_article` is told
    to leave the stored value alone. Passing `False` here put every retired
    product back on sale the moment one appeared on an order.
    """
    return OneCProduct(
        article=line.article,
        name=line.name,
        brand=getattr(line, "brand", None),
        unit=line.unit,
        unit_price=to_amount(line.unit_price_gross),
    )


def _resolve_lines(payload: OneCOrder) -> tuple[dict[str, Article], dict[str, object]]:
    """Every line under the one product it means. BR-45, BR-59, BR-90, BR-91.

    Returns the products this payload touches, and the lines keyed by product.
    Both are keyed on the product rather than the article number (BR-90), which
    is what every later step joins on — the diff below, the position's foreign
    key, the barcode a scan resolves to. An article shared by two manufacturers
    therefore gives two entries and not one overwriting the other.

    **Each line is resolved exactly once**, and that is the whole of this
    function's job. It used to be two passes — one creating the products, one
    keying the lines — and they asked the catalogue the same question either
    side of a write. BR-91 answers a brandless name by counting how many
    products carry the article, so creating a product *changes that answer*: a
    payload naming JAPKO 1234 and a brandless 1234 resolved the second line to
    one product in the first pass and a different one in the second, and the
    diff then looked up a key nothing had created — `KeyError`, a 500 on the
    webhook, and the order lost (`record_inbound` answers the retry
    `duplicate`). It depended on the order of the lines inside the payload, so
    the same two lines loaded cleanly one way round and threw the other.

    **Stated brands are resolved first, and that is what makes the answer
    independent of line order.** A stated brand decides on its own (BR-91) and
    never consults the catalogue, so those lines cannot be affected by anything
    here. Running them first means a brandless line is then counted against
    every product this order names — so a payload carrying `JAPKO - ...` and a
    brandless line for the same article reads that article as shared, whichever
    order the two arrive in, and the brandless line is recorded under no brand.
    BR-61 blocks it, the manager hears about it when the order arrives, and
    BR-89 is how they say which product it is.

    That is the outcome BR-91 asks for — *never guessed at* — and it was
    previously reached only when the branded line happened to come first. The
    other way round, the brandless line bound silently to whichever product
    already held the number, which is exactly the guess the rule forbids: a
    picker scanning the wrong goods and being believed.
    """
    # `brand_for` is the same function `upsert_article` resolves with, so this
    # partition cannot disagree with the keys it hands back.
    stated = [line for line in payload.lines if catalog_services.brand_for(line)]
    unstated = [line for line in payload.lines if not catalog_services.brand_for(line)]

    articles: dict[str, Article] = {}
    keyed: dict[str, object] = {}

    for line in stated + unstated:
        article, _created = upsert_article(_product_from_line(line))
        # The key comes back from the resolution that created or found the row,
        # so it always names a product that exists. Asking a second time is what
        # this function exists not to do.
        if article.pk in keyed:
            # BR-45: a duplicate product is rejected and raised to the manager,
            # never guessed at — an ambiguous diff can raise a return-to-shelf
            # task against the wrong line.
            #
            # It is the same *product* twice, not the same article number. An
            # order carrying JAPKO 1234 and FEBI 1234 is two brake pads from two
            # manufacturers, is entirely ordinary, and was refused outright
            # while the article alone was the key.
            raise WmsError(
                "DUPLICATE_ARTICLE",
                {"article": line.article, "brand": article.brand},
            )
        articles[article.pk] = article
        keyed[article.pk] = line

    return articles, keyed


@transaction.atomic
def apply_order_payload(payload: OneCOrder, *, actor=None) -> Order:
    """Create or update one order from a full 1C payload. BR-81.

    Idempotent by construction: applying the same payload twice produces the
    same state, because every decision is a comparison against the stored copy
    rather than an increment.
    """
    articles, lines = _resolve_lines(payload)

    order = _find_order(payload)
    created = order is None
    day = business_date()

    if created:
        order = Order(
            doc_year=payload.doc_year,
            doc_number=payload.doc_number,
            external_guid=payload.guid,
            received_at=now(),
        )

    order.customer_code = payload.customer_code
    order.customer_name = payload.customer_name  # BR-38: pickers see the name
    order.channel = detect_channel(payload.sales_agent, payload.driver_name)
    order.driver_name = payload.driver_name
    order.sales_agent = payload.sales_agent
    order.order_comment = payload.comment  # BR-41: displayed, never parsed
    order.order_date = payload.order_date
    if created:
        # BR-50: computed once, at intake. Recomputing it on a later update
        # would move an order between groups halfway through a day.
        order.business_date = day
    order.group_key = group_key_for(order.channel, order.customer_code, order.business_date)
    if payload.guid:
        order.external_guid = payload.guid
    if not created:
        order.last_1c_update_at = now()
        # An update on a deleted order revives it: BR-63 makes deletion explicit
        # in both directions.
        order.is_deleted = False
        order.deleted_at = None
    order.save()

    changes = _diff_positions(order, lines, articles, actor=actor)

    # Flow 6: an order emptied entirely disappears from the WMS.
    #
    # The test is on what **1C sent**, not on what positions survived the diff,
    # and the difference is the whole of this bug. `_remove_line` keeps a
    # position that had units picked against it, because a return-to-shelf task
    # points at it — so an order cancelled mid-pick still had positions, fell
    # through to `_refresh_completion`, and was marked collected: none of the
    # surviving return states is outstanding, so nothing was owed.
    #
    # **That put an `order.completed` event on the outbox for an order 1C had
    # just cancelled**, carrying an empty line list, for an operator to read as
    # a delivery that went out.
    if not lines:
        return _soft_delete(order, actor=actor, reason="emptied")

    # BR-17, scoped to the lines this update actually changed. Order matters:
    # resolution can return a blocked position to the pool, which is work owed
    # again, so completion is settled afterwards rather than before.
    _resolve_discrepancies_for(order, changes, actor=actor)
    _refresh_completion(order, actor=actor)

    audit.record(
        "order",
        order.pk,
        "created" if created else "updated",
        actor=actor,
        detail={"source": "1c", **changes},
    )
    _announce(order, changes, created=created)
    flag_catalog_gaps(order)  # BR-61
    return order


def _find_order(payload: OneCOrder) -> Order | None:
    """BR-68: the key is (year, document number), or the GUID where one exists."""
    if payload.guid:
        found = Order.objects.filter(external_guid=payload.guid).first()
        if found:
            return found
    return Order.objects.filter(
        doc_year=payload.doc_year, doc_number=payload.doc_number
    ).first()


def _diff_positions(order: Order, incoming: dict, articles, *, actor) -> dict:
    """Doc 01 Flow 6, matched by product (BR-60, BR-90).

    Both sides are keyed on the product, so `Position.article_id` — which holds
    the product key — lines up with what the payload resolved to. Matching on
    the article number alone would pair a JAPKO line with a FEBI position the
    moment one order carried both.
    """
    existing = {p.article_id: p for p in order.positions.all()}

    added, raised, reduced, removed, reopened = [], [], [], [], []

    for article_id, line in incoming.items():
        article = articles[article_id]
        position = existing.get(article_id)
        if position is None:
            Position.objects.create(
                order=order,
                article=article,
                line_name=line.name,  # 1C's name at intake, display only
                # Copied onto the position: reclassifying the article later must
                # not silently move work already sitting in a queue.
                department=article.department,
                qty_required=line.quantity,
                unit_price_gross=to_amount(line.unit_price_gross),
                discount=to_amount(line.discount),
                amount_net=to_amount(line.amount_net),
            )
            added.append(article_id)
            continue

        # BR-42: the snapshot updates, but a report already issued is computed
        # from what the snapshot held when it was run, so it never changes.
        position.line_name = line.name
        position.unit_price_gross = to_amount(line.unit_price_gross)
        position.discount = to_amount(line.discount)
        position.amount_net = to_amount(line.amount_net)

        # Before the quantity is compared, not after: a line can come back at a
        # different size, and the branches below only reset a status they
        # recognise. Reopening first means they act on a plain vacant position
        # and need to know nothing about where it has been.
        if _reopen_returned_line(position):
            reopened.append(article_id)

        if line.quantity > position.qty_required:
            position.qty_required = line.quantity
            # Work reappears: a completed line that grew is outstanding again.
            if position.status == PositionStatus.COMPLETED:
                position.status = PositionStatus.VACANT
                position.completed_at = None
            raised.append(article_id)
        elif line.quantity < position.qty_required:
            _reduce_line(order, position, line.quantity, actor=actor)
            reduced.append(article_id)
        position.save()

    for article_id, position in existing.items():
        if article_id not in incoming:
            _remove_line(order, position, actor=actor)
            removed.append(article_id)

    return {
        "added": added,
        "raised": raised,
        "reduced": reduced,
        "removed": removed,
        # Kept apart from `added`, which means a position was created. These
        # already existed and were given up; a manager reading the audit trail
        # needs to see that a line came back rather than arrived.
        "reopened": reopened,
    }


def _reopen_returned_line(position: Position) -> bool:
    """Flow 6: a line 1C removed and then asks for again is work once more.

    1C sends the whole order on every update (BR-81), so a line coming back
    arrives as an ordinary line on an ordinary payload. The position for it is
    still there — `_remove_line` keeps one that had units picked against it,
    because a return-to-shelf task points at it — sitting in `returned` or
    `return_to_shelf`.

    Until this ran, nothing moved it out of either. The quantity had usually not
    changed, so neither the raised branch nor the reduced branch fired and the
    status was simply left alone. That left the line invisible from both
    directions at once: not `vacant`, so no picker could claim it; not
    outstanding, so it did not stop the order completing. **The order closed as
    collected and the customer was short that line, with nothing anywhere
    recording that it had been missed.**

    The same shape reaches here from BR-63. `delete_order` puts every unpicked
    position into `returned`, and an update on a deleted order revives it — so
    without this, a deleted order that 1C sends again comes back with every one
    of its lines stuck and the whole order completing on arrival.

    **A pending return task is deliberately left alone.** Those units are
    physically off the shelf, on a trolley or a counter, and they still have to
    go back; the task is what makes that happen and BR-49 lets anybody close it.
    Reopening the position does not cancel it, and `complete_return_task` only
    forces `returned` onto a position still sitting in `return_to_shelf` — so it
    finds this one already `vacant` and leaves it be. One rule, one place.

    What that costs is a picker sent to a shelf whose units are still on
    somebody's trolley. They report `not found`, the position comes back round,
    and the order is late. The alternative is the line never being picked at
    all, which is a short delivery nobody finds out about.
    """
    if position.status not in GIVEN_UP_STATUSES:
        return False

    position.status = PositionStatus.VACANT
    # The units were given up when the line was removed, and the return task is
    # what puts them back. Whoever picks this now starts from nothing.
    position.qty_picked = 0
    position.holder = None  # already clear on both paths here; cheap to mean it
    position.completed_at = None
    return True


def _reduce_line(order: Order, position: Position, new_quantity: int, *, actor) -> None:
    """Flow 6: reduced quantity with work already picked owes a return to the shelf."""
    if position.qty_picked > new_quantity:
        _create_return_task(
            order,
            position,
            position.qty_picked - new_quantity,
            ReturnReason.QTY_REDUCED,
            actor=actor,
        )
        position.qty_picked = new_quantity
    position.qty_required = new_quantity
    if position.qty_picked >= new_quantity and position.status in (
        PositionStatus.VACANT,
        PositionStatus.PENDING,
    ):
        holder = position.holder if position.status == PositionStatus.PENDING else None
        position.status = PositionStatus.COMPLETED
        position.holder = None  # releases the BR-02 lock
        position.completed_at = now()
        if holder:
            # They are standing at the shelf with this in their hands, and the
            # lock banner is about to vanish with no explanation. A force-release
            # (BR-06) and a reassignment (BR-74) both say what happened; this
            # path took the position away in silence, which reads as the app
            # losing their work rather than as 1C having changed the order.
            notify.notify_user(
                holder,
                type=NotificationType.ORDER_UPDATED,
                title="პოზიცია დაიხურა",
                body=f"{position.line_name} — 1C-მ რაოდენობა შეამცირა.",
                order=order,
            )


def _remove_line(order: Order, position: Position, *, actor, reason=ReturnReason.LINE_REMOVED):
    """Flow 6: a deleted line with nothing picked simply disappears.

    With work already picked the row stays, because a return-to-shelf task
    references it and the audit trail needs it (status diagram: COMPLETED →
    RETURN_TO_SHELF → RETURNED).

    **A line already given up is left exactly as it is**, which is what makes
    `apply_order_payload` idempotent for a removal — the claim its own docstring
    makes, and did not keep. Removing an already-removed line used to raise a
    *second* return-to-shelf task for units that already owed one trip, so a
    picker was told to put the same bottle back twice; and once the first task
    had been closed, `qty_picked` was back to zero, so the next removal deleted
    the position and left every task pointing at it orphaned.

    Not a hypothetical replay. `ResyncView` calls `apply_order_payload` with no
    inbox key in front of it, and BR-65 reconciliation exists precisely to be
    run again.
    """
    if position.status in GIVEN_UP_STATUSES:
        return

    if position.qty_picked > 0:
        _create_return_task(order, position, position.qty_picked, reason, actor=actor)
        position.status = PositionStatus.RETURN_TO_SHELF
        position.holder = None
        position.save(update_fields=["status", "holder"])
    else:
        position.delete()


def _create_return_task(order, position, qty: int, reason: str, *, actor) -> ReturnToShelfTask:
    """BR-19, BR-49: open to any picker, and completed with no scan."""
    task = ReturnToShelfTask.objects.create(
        order=order,
        position=position,
        article_id=position.article_id,
        item_name=position.line_name,
        qty=qty,
        reason=reason,
    )
    audit.record(
        "return_to_shelf",
        task.pk,
        "created",
        actor=actor,
        detail={"article": position.article_id, "qty": qty, "reason": reason},
    )
    return task


# --------------------------------------------------------------------------
# Completion — BR-05, BR-48, BR-83
# --------------------------------------------------------------------------


def outstanding_count(order: Order) -> int:
    return order.positions.filter(status__in=OUTSTANDING_STATUSES).count()


def _refresh_completion(order: Order, *, actor=None) -> None:
    """BR-05 and BR-48, in both directions.

    Completion reverses. 1C adding work to a completed order returns it to
    active, which doc 01 calls required behaviour rather than an edge case.
    """
    from apps.integration import services as integration

    has_outstanding = outstanding_count(order) > 0

    if not has_outstanding and order.status != OrderStatus.COMPLETED:
        if not order.positions.exists():
            return
        order.status = OrderStatus.COMPLETED
        order.completed_at = now()
        # **Every completion is numbered, because an order can complete more
        # than once and each time is a separate thing to tell 1C.**
        #
        # The outbox refuses a repeated idempotency key (BR-64), and the key was
        # `order-completed-<id>` — so the *second* completion enqueued nothing
        # at all. Doc 01 calls that reversal required behaviour rather than an
        # edge case: 1C appends four lines to a finished order, `5/5` becomes
        # `5/9`, the picker finishes it again. The truck then left with an order
        # 1C had no signal for, and BR-83's reservation released once and never
        # again.
        #
        # Numbered here rather than in the event builder so the count is a fact
        # about the order that survives in the database, the same shape BR-87
        # already uses for a re-forwarded discrepancy.
        order.completion_count += 1
        order.save(update_fields=["status", "completed_at", "completion_count"])
        audit.record(
            "order",
            order.pk,
            "completed",
            actor=actor,
            detail={"completion": order.completion_count},
        )
        # BR-83: the reservation releases when completion is signalled.
        integration.enqueue_order_completed(order)
        notify.notify_managers(
            type=NotificationType.ORDER_UPDATED,
            title="შეკვეთა დასრულდა",
            body=f"შეკვეთა {order.doc_number} შეგროვებულია.",
            order=order,
        )
    elif has_outstanding and order.status == OrderStatus.COMPLETED:
        order.status = OrderStatus.ACTIVE
        order.completed_at = None
        order.save(update_fields=["status", "completed_at"])
        audit.record("order", order.pk, "reopened", actor=actor)


def refresh_completion(order: Order, *, actor=None) -> None:
    """The picking service calls this after the last scan on an order."""
    _refresh_completion(order, actor=actor)


# --------------------------------------------------------------------------
# Deletion — BR-63
# --------------------------------------------------------------------------


@transaction.atomic
def delete_order(doc_year: int, doc_number: str, *, actor=None) -> Order | None:
    """BR-63: deletion arrives as an explicit event; silence never implies it.

    Everything already picked becomes a return-to-shelf task before the order
    disappears.
    """
    order = Order.objects.filter(doc_year=doc_year, doc_number=doc_number).first()
    if order is None or order.is_deleted:
        return order
    for position in order.positions.all():
        if position.qty_picked > 0:
            _create_return_task(
                order, position, position.qty_picked, ReturnReason.ORDER_DELETED, actor=actor
            )
            position.status = PositionStatus.RETURN_TO_SHELF
            position.holder = None
            position.save(update_fields=["status", "holder"])
        else:
            # Releases any BR-02 lock held on work that no longer exists.
            position.holder = None
            position.status = PositionStatus.RETURNED
            position.save(update_fields=["holder", "status"])
    return _soft_delete(order, actor=actor, reason="1c_delete")


def _soft_delete(order: Order, *, actor, reason: str) -> Order:
    """Soft, because deletion still creates tasks that reference the order."""
    order.is_deleted = True
    order.deleted_at = now()
    order.save(update_fields=["is_deleted", "deleted_at"])
    audit.record("order", order.pk, "deleted", actor=actor, detail={"reason": reason})
    notify.notify_order_event(
        order,
        {p.department for p in order.positions.all()},
        type=NotificationType.ORDER_DELETED,
        title="შეკვეთა წაიშალა",
        body=f"შეკვეთა {order.doc_number} აღარ არის აქტიური.",
    )
    return order


# --------------------------------------------------------------------------
# Side effects of intake
# --------------------------------------------------------------------------


def _resolve_discrepancies_for(order: Order, changes: dict, *, actor=None) -> None:
    """BR-17: a discrepancy resolves automatically when **the matching** order
    update arrives.

    A manager never closes one by hand, so this is the only path to `resolved`.
    The position returns to the pool only if the line still carries work.

    **Matching is the whole of it, and it was not being checked.** Every open
    discrepancy on the order was resolved by any update at all, so a price
    change on line B closed line A's not-found report: it left the manager's
    queue, the blocked position went back to `vacant`, and the next picker was
    sent to a shelf where the goods still were not. BR-15 exists precisely to
    keep that position out of the pool until somebody has actually fixed it.

    Worse, it fired on paths where 1C had changed nothing whatsoever.
    `ResyncView` and `reconcile_orders --resync` both re-apply an unchanged
    payload by design (BR-65), and each would have wiped the open-issue queue.

    The diff already reports exactly which products moved, and `_announce`
    already reads it for the same reason — so this asks the same question of the
    same answer. A line 1C did not touch keeps its discrepancy, which is the
    honest position: nothing has happened to it.
    """
    touched = (
        set(changes["added"])
        | set(changes["raised"])
        | set(changes["reduced"])
        | set(changes["removed"])
        | set(changes["reopened"])
    )
    if not touched:
        return

    open_ones = Discrepancy.objects.filter(
        order=order,
        position__article_id__in=touched,
        status__in=[DiscrepancyStatus.OPEN, DiscrepancyStatus.FORWARDED],
    ).select_related("position")

    for discrepancy in open_ones:
        discrepancy.status = DiscrepancyStatus.RESOLVED
        discrepancy.resolved_at = now()
        discrepancy.resolved_by_source = "1c_update"
        discrepancy.save(update_fields=["status", "resolved_at", "resolved_by_source"])
        audit.record("discrepancy", discrepancy.pk, "resolved", actor=actor,
                     detail={"source": "1c_update"})

        position = discrepancy.position
        if position and position.status in (
            PositionStatus.BLOCKED_NOT_FOUND,
            PositionStatus.BLOCKED_SHORT,
        ):
            position.refresh_from_db()
            if position.qty_picked < position.qty_required:
                position.status = PositionStatus.VACANT
                position.holder = None
                position.save(update_fields=["status", "holder"])


def flag_catalog_gaps(order: Order, *, only: set[str] | None = None) -> None:
    """BR-61: a position whose **product** has no barcode cannot be picked.

    The manager hears about it **as soon as 1C has answered**, not when a
    picker reaches the shelf. A product 1C has not been asked about yet is not a
    gap — its barcodes are on their way (`integration.fetch_missing_barcodes`),
    and that call runs this again for exactly the products it fetched, which is
    what `only` names. At intake, therefore, only products whose answer is
    already in hand can raise this.

    **The same question `claim_position` asks, and it was asking a different
    one.** This read `Article.has_barcodes`, which is about one article number;
    the claim gate reads `has_scannable_barcode`, which follows the BR-89
    renumbering link because a renumbered product's codes moved to the number
    that replaced it. So every renumbered product raised `შტრიხკოდი აკლია` to
    both managers on every order naming it, for a product that scans perfectly
    well — and a queue that cries wolf is a queue people stop reading.

    Two passes, because the cheap one answers for almost every row: the
    annotation is one query for the whole order, and only a product with no
    barcodes of its own is worth a second look. `apps/orders/serializers.py`
    resolves it the same way and for the same reason.
    """
    positions = order.positions.select_related("article").annotate(
        own_barcodes=Exists(Barcode.objects.filter(article_id=OuterRef("article_id")))
    )
    gaps = [
        position
        for position in positions
        if (only is None or position.article_id in only)
        and position.article.barcodes_fetched_at is not None
        and not position.own_barcodes
        and not catalog_services.has_scannable_barcode(position.article_id)
    ]
    if not gaps:
        return
    names = ", ".join(sorted({p.article_id for p in gaps}))
    notify.notify_managers(
        type=NotificationType.CATALOG_GAP,
        title="შტრიხკოდი აკლია",
        body=f"შეკვეთა {order.doc_number}: {names} — შტრიხკოდის გარეშე ვერ აიკრიფება.",
        order=order,
    )
    logger.warning("catalog_gap order=%s articles=%s", order.doc_number, names)


def _announce(order: Order, changes: dict, *, created: bool) -> None:
    """BR-35, BR-53: every affected team's clocked-in pickers hear about it."""
    # A reopened line is new work for whoever picks it (BR-35), and the team
    # that hears about it is the team that has to do it — so it counts here for
    # the same reason an added or raised line does.
    touched = set(changes["added"]) | set(changes["raised"]) | set(changes["reopened"])
    if created:
        departments = {p.department for p in order.positions.all()}
        title, body = "ახალი შეკვეთა", f"შეკვეთა {order.doc_number} — {order.customer_name}"
        event = NotificationType.ORDER_NEW
    else:
        if not any(changes.values()):
            return
        departments = {
            p.department for p in order.positions.all() if p.article_id in touched
        } or {p.department for p in order.positions.all()}
        title, body = "შეკვეთა განახლდა", f"შეკვეთა {order.doc_number} შეიცვალა."
        event = NotificationType.ORDER_UPDATED

    notify.notify_order_event(order, departments, type=event, title=title, body=body)


# --------------------------------------------------------------------------
# Queries — BR-47, BR-71, BR-77
# --------------------------------------------------------------------------


def orders_for_picker(user, *, scope: str = "active", view: str = "team", query: str = ""):
    """The picker's order list.

    `view=team` (default) applies BR-47. `view=all` is read-only (BR-55) and
    shows every order regardless of team.

    **`scope=past` is one Tbilisi business day (BR-50), not all of history.**

    It was every order the warehouse had ever completed, with no window and no
    limit — and the screen keeps both scopes loaded to put a count on each tab,
    polling both every three seconds. So each phone re-fetched the entire
    completed history twenty times a minute, and the response grew for the life
    of the installation. Fine on day one, and nothing in testing would ever show
    it.

    The ETag does not save this: `conditional()` hashes the payload it is
    given, so the queryset is evaluated, every order serialised and the group
    map assembled *before* anything can answer 304. What it saves is bandwidth,
    which was never the expensive part.

    A day is the window because it is the one this system already thinks in —
    grouping, the KPI header, the warehouse day. **A search escapes it**, so
    looking for an order by number still reaches back through everything;
    otherwise bounding the list would quietly break the one thing a picker uses
    it for.
    """
    # BR-13, BR-74: an order assigned to somebody else shows this picker only
    # what falls outside the assignee's reach — which for a picker on the same
    # team is nothing at all, so `my_total` goes to zero and the filter below
    # drops the order from their list entirely.
    mine = order_positions_open_to(user)
    status = OrderStatus.COMPLETED if scope == "past" else OrderStatus.ACTIVE

    qs = Order.objects.filter(is_deleted=False, status=status)
    if query:
        qs = qs.filter(
            Q(doc_number__icontains=query)
            | Q(customer_name__icontains=query)
            | Q(driver_name__icontains=query)
        )
    elif scope == "past":
        # Today only, in Tbilisi terms (BR-50) — a UTC date would file an order
        # completed at 01:00 under yesterday, and the picker who finished it
        # would not find it. Skipped entirely when there is a query, so a search
        # still reaches the whole history.
        start, _ = business_day_bounds(business_date())
        qs = qs.filter(completed_at__gte=start)

    qs = qs.annotate(
        my_total=Count("positions", filter=mine, distinct=True),
        my_done=Count(
            "positions",
            filter=mine & Q(positions__status=PositionStatus.COMPLETED),
            distinct=True,
        ),
        other_dept=Count("positions", filter=~mine, distinct=True),
        # The whole order, regardless of team. BR-48 says a picker's progress
        # counter shows their own share — which is right in the default view and
        # actively misleading in the all-items one, where they have asked to see
        # the whole warehouse's work and a card reading "0 / 1" is describing a
        # slice they did not ask about. Raised by the user: an order with one
        # oils position and two parts ones read "0 / 1" in both views.
        all_total=Count("positions", distinct=True),
        all_done=Count(
            "positions",
            filter=Q(positions__status=PositionStatus.COMPLETED),
            distinct=True,
        ),
    )
    if view != "all":
        # BR-77: an order emptied for one department disappears from that team's
        # list while staying visible to the other.
        qs = qs.filter(my_total__gt=0)

    # BR-71: urgent first, then oldest first. Newest at the bottom, so the
    # longest-waiting work stays near the top.
    return qs.order_by(
        Case(
            When(priority=Priority.URGENT, then=0),
            When(priority=Priority.HIGH, then=1),
            default=2,
            output_field=IntegerField(),
        ),
        "received_at",
    )


# --------------------------------------------------------------------------
# Who an assigned order belongs to — BR-13, BR-74
# --------------------------------------------------------------------------
#
# Raised by the user, 24 August 2026, from the floor: an order assigned to one
# picker was still listed for their colleagues, with its position badged
# "free" — work they could see, could not take, and had no way to understand
# was already spoken for.
#
# **Assignment reserves what the assignee can actually pick, and nothing else.**
# That is BR-13 ("assignment never overrides department routing") turned into a
# rule about visibility rather than only about claiming. Their reach is their
# own team plus `both`, which either team may pick. Everything outside it stays
# with the team it routes to — otherwise a mixed order handed to an oils picker
# would strand its parts positions, and BR-48 makes order completion depend on
# every department, so the order could never finish until somebody noticed and
# unassigned it.
#
# The three lookups below say the same thing in three places — a `Position`
# queryset, an `Order` queryset, and one object in hand — and they must stay in
# step. All three are written with **positive** lookups on purpose: negating a
# condition across a multi-valued relation makes Django build an exclusion
# subquery, which inside `Count(filter=...)` counts something other than what it
# reads as.


def _other_teams(team: str) -> list[str]:
    """Every team but this one.

    Departments and teams share their value space by design — BR-12 routes
    `oils` to the oils team — which is what lets one string be compared against
    both, as `position.department in (user.team, Department.BOTH)` already does
    throughout this codebase.
    """
    return [d for d in (Department.OILS, Department.PARTS) if d != team]


def positions_open_to(user) -> Q:
    """For a `Position` queryset: what department routing and assignment leave
    open to this picker. Says nothing about status, barcodes or BR-02."""
    return Q(department__in=[user.team, Department.BOTH]) & (
        Q(order__assigned_to__isnull=True)
        | Q(order__assigned_to=user)
        # Assigned to the other team: their reach does not cover our own
        # department's items, so those stay ours. `both` items do fall inside
        # it, and go with the assignee.
        | (
            Q(order__assigned_to__team__in=_other_teams(user.team))
            & Q(department=user.team)
        )
    )


def order_positions_open_to(user) -> Q:
    """The same rule from an `Order` queryset, for counting a picker's share."""
    return (
        (Q(assigned_to__isnull=True) | Q(assigned_to=user))
        & Q(positions__department__in=[user.team, Department.BOTH])
    ) | (
        Q(assigned_to__team__in=_other_teams(user.team))
        & Q(positions__department=user.team)
    )


def pickable_by(department: str, order: Order, user) -> bool:
    """The same rule again, for one position already in hand."""
    if not user.team or department not in (user.team, Department.BOTH):
        return False  # BR-12
    assignee = order.assigned_to if order.assigned_to_id else None
    if assignee is None or assignee.id == user.id:
        return True
    return department == user.team and assignee.team != user.team


def group_order_numbers(order: Order) -> list[str]:
    """BR-11: grouping is presentational, so this is a list of numbers, not a merge."""
    if not order.group_key:
        return [order.doc_number]
    return list(
        Order.objects.filter(group_key=order.group_key, is_deleted=False)
        .order_by("received_at")
        .values_list("doc_number", flat=True)
    )


def departments_map(orders) -> dict[int, list[str]]:
    """Which departments each order needs, for a whole page in one query.

    The manager's assign control uses it to offer only the pickers who could
    actually take the order (BR-12). Without it the list offers everybody, and
    choosing the wrong team is refused by the server after the fact — a control
    that draws an option the rules will refuse reads as a broken app, which is
    the same defect `claimable` was fixed for (doc 06 §5).
    """
    orders = list(orders)
    if not orders:
        return {}

    rows = (
        Position.objects.filter(order_id__in=[o.pk for o in orders])
        .values_list("order_id", "department")
        .distinct()
    )
    found: dict[int, list[str]] = {}
    for order_id, department in rows:
        found.setdefault(order_id, []).append(department)
    return {o.pk: sorted(found.get(o.pk, [])) for o in orders}


def group_order_numbers_map(orders) -> dict[int, list[str]]:
    """BR-11 for a whole page, in one query rather than one per card.

    Doc 02 §3.3 justifies polling on the basis that each request is "an indexed
    read of a few rows". Calling `group_order_numbers` per card made the
    picker's 3-second poll cost 1 + N queries and grow with the number of open
    orders, which quietly broke that premise.
    """
    orders = list(orders)
    keys = {o.group_key for o in orders if o.group_key}

    grouped: dict[str, list[str]] = {}
    if keys:
        rows = (
            Order.objects.filter(group_key__in=keys, is_deleted=False)
            .order_by("received_at")
            .values_list("group_key", "doc_number")
        )
        for key, number in rows:
            grouped.setdefault(key, []).append(number)

    return {
        o.pk: (grouped.get(o.group_key) or [o.doc_number]) if o.group_key else [o.doc_number]
        for o in orders
    }


def reserved_stock(articles: list[str] | None = None) -> dict[str, int]:
    """BR-20, BR-82, BR-83. There is no stock table.

    Total quantity is fetched live from 1C per article and combined with this
    figure at query time, so nothing drifts and nothing needs reconciling.
    """
    # What the warehouse still owes to orders, which is what BR-22 subtracts
    # from 1C's live total.
    #
    # `RETURN_TO_SHELF` belongs in this exclusion and was missing from it.
    # `_remove_line` keeps a position that had units picked against it — a
    # return task points at it — and leaves `qty_required` at the old value, so
    # a line 1C had *deleted* went on reserving `qty_required - qty_picked`
    # until somebody closed the task, and for ever if nobody did. Available
    # stock read low for goods nothing was waiting for.
    #
    # Written as `COMPLETED` plus `GIVEN_UP_STATUSES` rather than a third list
    # of status names, so a state added to one cannot go missing from the other.
    # The two blocked states stay in: the line is still on the order and still
    # owed, whatever the shelf turned out to hold.
    qs = Position.objects.filter(
        order__status=OrderStatus.ACTIVE, order__is_deleted=False
    ).exclude(status__in=[PositionStatus.COMPLETED, *GIVEN_UP_STATUSES])
    if articles:
        qs = qs.filter(article_id__in=articles)
    rows = qs.values("article_id").annotate(reserved=Sum(F("qty_required") - F("qty_picked")))
    return {row["article_id"]: int(row["reserved"] or 0) for row in rows}


# --------------------------------------------------------------------------
# Manager actions — BR-08, BR-74
# --------------------------------------------------------------------------


@transaction.atomic
def assign_order(order: Order, assignee, *, actor) -> Order:
    """BR-74: assign, reassign, or unassign at any point, including mid-pick.

    BR-13 is not enforced here but at claim time: assignment never overrides
    department routing, so an oils picker handed a mixed order still receives
    only the oils positions.
    """
    _refuse_a_pointless_assignment(order, assignee)
    order.assigned_to = assignee
    order.assigned_at = now() if assignee else None
    order.save(update_fields=["assigned_to", "assigned_at"])
    released = _release_for_assignee(order, assignee, actor=actor)
    audit.record(
        "order",
        order.pk,
        "assigned",
        actor=actor,
        detail={
            "userId": assignee.id if assignee else None,
            "releasedPositions": [p.id for p in released],
        },
    )
    if assignee:
        notify.notify_user(
            assignee,
            type=NotificationType.ORDER_UPDATED,
            title="შეკვეთა მოგენიჭათ",
            body=f"შეკვეთა {order.doc_number} — {order.customer_name}",
            order=order,
        )
    return order


def _refuse_a_pointless_assignment(order: Order, assignee) -> None:
    """An assignment that reserves nothing is worse than none. BR-12, BR-13.

    Found while fixing the visibility rule above, in the user's own test data:
    an order holding one **oils** item, assigned to a **parts** picker. BR-12
    says routing wins, so the assignee could not pick a single line of it — and
    every screen still showed the order as theirs. The manager believes the work
    is allocated, the assignee never sees it, and the item sits there.

    Refused rather than warned, because the manager has to choose somebody else
    for anything to happen and a warning they can click past is how the order
    stays unallocated. A **mixed** order is untouched by this: an oils picker
    handed one takes the oils half, and the parts half stays with the parts
    team, which is the whole point of the rule above.

    **Anybody who is not an active picker is refused before the team question is
    even asked**, and the early return on a missing team is what let them
    through. A manager has no team (BR-14), so an order assigned to one reserved
    nothing and reached nobody: `order_positions_open_to` counted zero for every
    picker, so the order left every order list; `positions_open_to` matched
    nothing, so the claim's conditional UPDATE touched no rows; and the picker
    who found it through a link was told `POSITION_NOT_CLAIMABLE` about a
    position their screen showed as free. The order simply stopped existing for
    the floor. A deactivated picker is the same outcome by a shorter route, with
    nobody able to sign in and release it.

    This is the case the function was written for, arriving by a different door.
    """
    if assignee is None:
        return

    if not assignee.is_picker:
        # BR-67: two roles, and only one of them picks.
        raise WmsError(
            "ASSIGNEE_CANNOT_PICK_IT",
            {"assignedTo": assignee.full_name, "team": assignee.team or ""},
        )
    if not assignee.is_active:
        # BR-86: the account is closed, so the work would freeze behind it.
        raise WmsError(
            "ASSIGNEE_CANNOT_PICK_IT",
            {"assignedTo": assignee.full_name, "team": assignee.team or ""},
        )
    if not assignee.team:
        # BR-14 makes this unreachable through the check constraint. Refused
        # rather than returned from, because the constraint is what makes it
        # impossible and this is what happens if that ever stops being true.
        raise WmsError(
            "ASSIGNEE_CANNOT_PICK_IT",
            {"assignedTo": assignee.full_name, "team": ""},
        )

    if order.positions.filter(department__in=[assignee.team, Department.BOTH]).exists():
        return

    raise WmsError(
        "ASSIGNEE_CANNOT_PICK_IT",
        {"assignedTo": assignee.full_name, "team": assignee.team},
    )


def _release_for_assignee(order: Order, assignee, *, actor) -> list[Position]:
    """Hand back anything the new assignee is now responsible for. BR-74.

    Raised by the user: they assigned an order whose position a colleague was
    already holding, and the colleague went on holding it — while the order
    itself had moved to somebody else. Two people believed they had the same
    work, and the app agreed with both of them.

    **Nothing is voided.** A released position keeps its scans and its count,
    exactly as a force-release does (BR-06): the units are physically off the
    shelf and staying with the order, and the next picker continues from where
    this one stopped. What changes hands is the claim, not the work done.

    `release_count` is deliberately not incremented. That counter answers "which
    items do pickers keep abandoning" (doc 06 §5) and this is not abandonment —
    it is a manager taking the item away, which is the same reason a
    force-release does not count either.

    Done here rather than through `picking.force_release`, which does the
    identical thing: this module never calls into `picking`'s rules (see the
    import note at the top of this file), and `Position` is an orders model.
    """
    if assignee is None:
        return []  # Unassigning strands nobody — the work simply reopens.

    stranded = list(
        order.positions.select_related("holder")
        .filter(
            status=PositionStatus.PENDING,
            # Only what the assignee could actually pick. A parts position held
            # by a parts picker is untouched by an order going to an oils one.
            department__in=[assignee.team, Department.BOTH],
        )
        .exclude(holder=assignee)
    )

    for position in stranded:
        previous = position.holder
        position.status = PositionStatus.VACANT
        position.holder = None
        position.claimed_at = None
        position.save(update_fields=["status", "holder", "claimed_at"])
        audit.record(
            "position",
            position.pk,
            "released_on_assignment",
            actor=actor,
            detail={
                "previousHolder": previous.id if previous else None,
                "assignedTo": assignee.id,
            },
        )
        if previous:
            # They may be standing at a shelf holding the goods, so this says
            # what happened rather than letting the banner simply vanish.
            notify.notify_user(
                previous,
                type=NotificationType.FORCE_RELEASED,
                title="პოზიცია გათავისუფლდა",
                body=f"{position.line_name} — შეკვეთა სხვა შემგროვებელს გადაეცა.",
                order=order,
            )
        logger.info(
            "position_released_on_assignment position=%s previous=%s assignee=%s",
            position.pk,
            previous.pk if previous else None,
            assignee.pk,
        )

    return stranded


@transaction.atomic
def set_priority(order: Order, priority: str, *, actor) -> Order:
    """BR-08: priority comes from the manager, never from 1C."""
    if priority not in Priority.values:
        raise WmsError("VALIDATION_ERROR", {"fields": {"priority": priority}})
    order.priority = priority
    order.save(update_fields=["priority"])
    audit.record("order", order.pk, "priority", actor=actor, detail={"priority": priority})
    return order
