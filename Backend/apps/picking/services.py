"""Picking rules. BR-01 to BR-06, BR-15 to BR-19, BR-39, BR-40, BR-49, BR-75, BR-87.

Business rules live here and nowhere else (doc 02 §4).

Two concurrency rules carry this module, and neither is enforced by convention:

* **BR-01** — a position is claimed exactly once. `claim_position` issues a
  conditional `UPDATE ... WHERE status = 'vacant'` and counts affected rows.
  It does **not** lock and does not need to: one statement decides the winner on
  either engine, and the loser sees zero affected rows.
* **BR-02** — one pending position per picker, enforced by a partial unique
  index. A second claim raises `IntegrityError`, which is mapped here. No
  service code can violate it.

`select_for_update()` appears in exactly one place — `_record_one_scan` — and
that is a deliberate exception rather than a loosening of the rule above. This
module was written for SQLite, where `transaction_mode = IMMEDIATE` takes the
write lock at BEGIN and so serialises everything; the rule was that a lock which
is a silent no-op on SQLite must never be the thing a rule rests on. PostgreSQL
is now a supported engine and has no such global write lock, so the two counting
reads that stand between a scan and its `UPDATE` need one real row lock. See the
comment there.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q

from apps.catalog import services as catalog_services
from apps.catalog.models import Barcode, Department
from apps.common import audit
from apps.common.errors import WmsError
from apps.common.timeutils import business_date, business_day_bounds, iso, now
from apps.integration import services as integration
from apps.notifications import services as notify
from apps.notifications.models import NotificationType
from apps.orders import services as order_services
from apps.orders.models import Order, OrderStatus, Position, PositionStatus, Scan
from apps.picking.models import (
    Discrepancy,
    DiscrepancyStatus,
    DiscrepancyType,
    ReturnReason,
    ReturnTaskStatus,
    ReturnToShelfTask,
)

logger = logging.getLogger("wms.picking")


# --------------------------------------------------------------------------
# Claiming — BR-01, BR-02, BR-12, BR-13, BR-61
# --------------------------------------------------------------------------


def claim_position(user, position_id: int) -> Position:
    """Take one position, or explain precisely why not."""
    position = (
        Position.objects.select_related("order", "article")
        .filter(pk=position_id)
        .first()
    )
    if position is None:
        raise WmsError("NOT_FOUND")

    # BR-61: a position whose article has no barcode cannot be picked, because
    # BR-03 forbids completion without a scan. Refuse before the lock rather
    # than stranding the picker holding an unpickable position.
    # BR-61, and BR-89: a renumbered product is pickable through the number
    # that replaced it, because that is where its barcodes went.
    #
    # A product 1C has not been asked about yet — the worker is down, or the
    # order landed a moment ago — is asked about now rather than refused, so a
    # stopped worker cannot stop picking. Outside any transaction: this can
    # take up to 1C's three seconds. 1C unreachable leaves the refusal below.
    if (
        not catalog_services.has_scannable_barcode(position.article_id)
        and position.article.barcodes_fetched_at is None
    ):
        try:
            integration.fetch_barcodes_for([position.article_id])
        except WmsError as exc:
            if exc.code != "ONEC_UNAVAILABLE":
                raise
            logger.warning("claim_barcodes_unavailable article=%s", position.article_id)
    if not catalog_services.has_scannable_barcode(position.article_id):
        raise WmsError("NO_BARCODES", {"article": position.article_id})

    stamped = now()
    try:
        with transaction.atomic():
            updated = (
                Position.objects.filter(
                    pk=position_id,
                    status=PositionStatus.VACANT,
                    order__is_deleted=False,
                )
                # BR-12 and BR-13 together, from one place so the list, the
                # order screen and this cannot disagree: department routing
                # decides who may pick, and an assignment reserves only what
                # the assignee can pick. An order handed to an oils picker
                # leaves its parts positions with the parts team — otherwise
                # they could never be picked at all, and BR-48 would leave the
                # order permanently unfinished.
                .filter(order_services.positions_open_to(user))
                .update(status=PositionStatus.PENDING, holder=user, claimed_at=stamped)
            )
    except IntegrityError as exc:
        # BR-02: the partial unique index refused a second pending position.
        held = user.held_position
        raise WmsError(
            "PICKER_ALREADY_HOLDING",
            {"heldPosition": _held_summary(held)} if held else {},
        ) from exc

    if updated == 0:
        _explain_failed_claim(user, position_id)

    position.refresh_from_db()
    audit.record("position", position.pk, "claimed", actor=user)
    logger.info("position_claimed position=%s user=%s", position.pk, user.pk)
    return position


def _explain_failed_claim(user, position_id: int) -> None:
    """Zero rows affected. Re-read to say which rule refused, and raise."""
    position = (
        Position.objects.select_related("order", "order__assigned_to", "holder")
        .filter(pk=position_id)
        .first()
    )
    if position is None or position.order.is_deleted:
        raise WmsError("NOT_FOUND")

    if position.status == PositionStatus.PENDING and position.holder_id != user.id:
        # BR-01: the position stays visible, labelled with the holder's name.
        raise WmsError(
            "POSITION_ALREADY_HELD",
            {"holderName": position.holder.full_name if position.holder else ""},
        )
    if position.holder_id == user.id:
        return  # already ours; the claim was a retry
    if position.department not in (user.team, Department.BOTH):
        raise WmsError("WRONG_DEPARTMENT", {"department": position.department})
    if not order_services.pickable_by(position.department, position.order, user):
        # Reachable only for a position inside the assignee's own reach; one
        # outside it is claimable and never arrives here.
        raise WmsError(
            "ORDER_ASSIGNED_TO_OTHER", {"assignedTo": position.order.assigned_to.full_name}
        )
    raise WmsError("POSITION_NOT_CLAIMABLE", {"status": position.status})


def _held_summary(position: Position | None) -> dict | None:
    """What `GET /me` and the BR-02 rejection both show in the lock banner.

    The shape itself lives on `Position.summary()` so `accounts` can render a
    held position without importing this module.
    """
    return position.summary() if position is not None else None


held_summary = _held_summary


@transaction.atomic
def release_position(user, position_id: int) -> Position:
    """The picker puts a position back. BR-06: only a person unlocks one.

    **Scanned units are not voided**, unlike a shortage or a not-found report
    (BR-75). The picker has physically taken those units off the shelf and they
    stay with the order, so the count stays too and the next person continues
    from where this one stopped. The app warns before releasing when a count
    exists, because "leave the 5 you have with the order" is the one instruction
    that keeps that true — silently putting the position back would leave the
    next picker looking for seven bottles while five are on somebody's trolley.

    `release_count` is incremented so a manager can see an item that people keep
    abandoning; see the field's own note for why this is counted rather than
    capped.
    """
    position = Position.objects.select_related("order").get(pk=position_id)
    if position.holder_id != user.id:
        raise WmsError("NOT_HOLDER")
    position.status = PositionStatus.VACANT
    position.holder = None
    position.claimed_at = None
    # F() rather than a read-modify-write: two releases racing would otherwise
    # both read the same number and one increment would vanish.
    position.release_count = F("release_count") + 1
    position.save(update_fields=["status", "holder", "claimed_at", "release_count"])
    # `F()` leaves the attribute as an expression rather than a number, and
    # callers serialise this object straight afterwards.
    position.refresh_from_db(fields=["release_count"])
    audit.record("position", position.pk, "released", actor=user)
    return position


@transaction.atomic
def force_release(position_id: int, *, actor) -> Position:
    """BR-06: a manager returns a **pending** position to vacant.

    Force-release voids nothing — it only clears the holder — and tells the
    affected picker, who otherwise learns of it from a vanishing banner.

    **Pending, and nothing else.** There was no status check at all, and BR-06
    describes exactly one transition: somebody is holding this and a manager
    takes it off them. Applied to a completed position it produced a row that
    was vacant on an order still reading `completed` — nothing recomputed the
    order — and whose `qty_picked` already equalled `qty_required`, so the first
    scan any picker made on it was refused as `OVER_QUANTITY` (BR-40). Claimable,
    unpickable, un-completable, and sitting on an order the warehouse believed
    had gone out.

    **A cancelled order needs no check of its own here**, which is worth saying
    because the absence looks like an omission. BR-63 deletion, and an update
    that empties an order, both leave every position either deleted outright or
    in one of the return states — never pending — so the single line below
    already refuses them. A second check on `order.is_deleted` could not fire,
    and doc 06 §11 is blunt about what a guard that can never fire costs: it
    reads as protection and sends whoever maintains it hunting for a case that
    does not exist.
    """
    position = Position.objects.select_related("order", "holder").get(pk=position_id)

    if position.status != PositionStatus.PENDING:
        raise WmsError("POSITION_NOT_CLAIMABLE", {"status": position.status})

    previous = position.holder
    position.status = PositionStatus.VACANT
    position.holder = None
    position.claimed_at = None
    position.save(update_fields=["status", "holder", "claimed_at"])
    audit.record(
        "position",
        position.pk,
        "force_released",
        actor=actor,
        detail={"previousHolder": previous.id if previous else None},
    )
    if previous:
        notify.notify_user(
            previous,
            type=NotificationType.FORCE_RELEASED,
            title="პოზიცია გათავისუფლდა",
            body=f"{position.line_name} — მენეჯერმა გაათავისუფლა.",
            order=position.order,
        )
    return position


def manual_complete(position_id: int, comment: str, *, actor) -> Position:
    """BR-88: a manager completes a position that cannot be scanned.

    **This does not weaken BR-03.** Nobody types a quantity: the picker's app
    has no such control and never will, and the quantity recorded here is
    always the quantity the order required. What a manager supplies is an
    authorisation and a reason, not a number.

    It exists for exactly one situation, and the narrowness is deliberate. A
    picker who cannot find the product reports "not found", and one who finds
    too few reports a shortage — **neither of those needs a scan**, so both are
    already covered from the picker's own phone. What was left with no way out
    was: the units are here, they are the right units, and the code will not
    read. A damaged label, a curved bottle under bad light, a product the
    warehouse has never barcoded and cannot label until the printer is free.
    Before this, that picker stood at a shelf with no move to make.

    The cost is that a unit leaves the warehouse without a scan behind it, so
    every one of these is recorded with a name, a time and a mandatory reason,
    counted on the dashboard where a manager will see it accumulate, and told
    to the picker who was waiting.
    """
    comment = (comment or "").strip()
    if not comment:
        raise WmsError("COMMENT_REQUIRED")

    with transaction.atomic():
        position = Position.objects.select_related("order", "holder").get(pk=position_id)

        # A cancelled order is already refused by the two status checks below,
        # for the reason `force_release` sets out: deletion leaves nothing on an
        # order in a state this accepts. No `is_deleted` check, because it could
        # never fire (doc 06 §11).
        if position.status == PositionStatus.COMPLETED:
            # Two managers on the same call. The first one's record stands.
            raise WmsError("POSITION_NOT_CLAIMABLE", {"status": position.status})
        if position.status in (PositionStatus.RETURN_TO_SHELF, PositionStatus.RETURNED):
            # These units are on their way back to the shelf (BR-49). Completing
            # them would count stock out of the door twice.
            raise WmsError("POSITION_NOT_CLAIMABLE", {"status": position.status})

        previous_holder = position.holder

        position.qty_picked = position.qty_required
        position.status = PositionStatus.COMPLETED
        position.holder = None  # releases the BR-02 lock, as a scan would
        position.completed_at = now()
        position.manually_completed_at = position.completed_at
        position.manually_completed_by = actor
        position.manual_reason = comment
        position.save(
            update_fields=[
                "qty_picked",
                "status",
                "holder",
                "completed_at",
                "manually_completed_at",
                "manually_completed_by",
                "manual_reason",
            ]
        )

        audit.record(
            "position",
            position.pk,
            "manually_completed",
            actor=actor,
            detail={
                "qty": position.qty_required,
                "reason": comment,
                "previousHolder": previous_holder.id if previous_holder else None,
            },
        )
        _close_discrepancies_satisfied_by(position, actor=actor)
        logger.info(
            "position_manually_completed position=%d qty=%d actor=%s",
            position.pk,
            position.qty_required,
            actor.username,
        )

        order = Order.objects.get(pk=position.order_id)
        order_services.refresh_completion(order, actor=actor)

    # The picker is standing at the shelf waiting to be told they can move on.
    if previous_holder:
        notify.notify_user(
            previous_holder,
            type=NotificationType.FORCE_RELEASED,
            title="პოზიცია დახურა მენეჯერმა",
            body=f"{position.line_name} — მენეჯერმა ხელით დაადასტურა.",
            order=position.order,
        )

    return position


def _close_discrepancies_satisfied_by(position: Position, *, actor) -> int:
    """The line was collected, so a report saying it could not be is moot. BR-88.

    **This is not a manager closing a discrepancy by hand**, which BR-17 forbids
    and which has no service function and no endpoint. It is the report's own
    subject being satisfied: BR-88 closes the position at the full quantity the
    order asked for, so "not found" and "short" have both stopped being true of
    it. Recorded under its own `resolved_by_source` so the trail says which
    thing happened, exactly as `1c_update` does for BR-17.

    Without it the entry was immortal. A picker reports *not found*; a manager
    walks over, finds the goods, and closes the position because the label will
    not scan — and the report stays `open` in the manager's queue for ever,
    because 1C has no reason to send an update for a line that is already
    satisfied and BR-17 makes that the only other way out. The queue is a work
    list, so every one of these is a permanent piece of work nobody can do.
    """
    open_ones = Discrepancy.objects.filter(
        position=position,
        status__in=[DiscrepancyStatus.OPEN, DiscrepancyStatus.FORWARDED],
    )
    closed = 0
    for discrepancy in open_ones:
        discrepancy.status = DiscrepancyStatus.RESOLVED
        discrepancy.resolved_at = now()
        discrepancy.resolved_by_source = "manual_completion"
        discrepancy.save(update_fields=["status", "resolved_at", "resolved_by_source"])
        audit.record(
            "discrepancy",
            discrepancy.pk,
            "resolved",
            actor=actor,
            detail={"source": "manual_completion", "position": position.pk},
        )
        closed += 1
    return closed


# --------------------------------------------------------------------------
# Scanning — BR-03, BR-39, BR-40, BR-72
# --------------------------------------------------------------------------


def record_scan(user, position_id: int, barcode: str, client_uuid: str | uuid.UUID) -> dict:
    """One scan. The whole thing is one transaction, per doc 02 §8.

    `transaction_mode = IMMEDIATE` takes the write lock as the transaction
    opens, so two scans on one position cannot interleave; the
    `ck_position_not_overpicked` check constraint backs it up, so an over-picked
    row cannot persist even from a defective service.
    """
    key = uuid.UUID(str(client_uuid))

    # Idempotent retry (doc 02 §9.1): a scan whose response was lost must return
    # the same result rather than counting twice.
    replay = _replayed_scan(key)
    if replay is not None:
        return replay

    # BR-37: 1C holds the barcodes. A code the copy has never seen is looked up
    # once, before the transaction below opens and takes the write lock; after
    # that the scan reads only the copy. `UNKNOWN_BARCODE` comes from inside,
    # unchanged, when 1C does not know it either.
    integration.ensure_barcode_known(barcode)

    try:
        return _record_one_scan(user, position_id, barcode, key)
    except IntegrityError:
        # The unique index on `client_uuid` refused the insert, which means the
        # check above missed one. It can: that read happens *before* the
        # transaction opens, so two requests carrying the same id can both find
        # nothing and both come through. The check handles the ordinary retry —
        # a lost response, sent again — and this handles the overlapping one,
        # which needs a proxy or a client that retries without waiting.
        #
        # Re-read only here, after the block has rolled back: a broken
        # transaction cannot be queried, which is why this is not caught around
        # the insert itself.
        replay = _replayed_scan(key)
        if replay is None:
            raise  # a different constraint, and not ours to swallow
        logger.info("scan_replayed_after_race position=%s uuid=%s", position_id, key)
        return replay


def _replayed_scan(key: uuid.UUID) -> dict | None:
    """The answer this scan already got, or None if it is new."""
    previous = Scan.objects.filter(client_uuid=key).select_related("position").first()
    if previous is None:
        return None
    return _scan_result(previous.position, previous, order_completed=None)


def _record_one_scan(user, position_id: int, barcode: str, key: uuid.UUID) -> dict:
    """The scan itself, in one transaction."""
    with transaction.atomic():
        try:
            code = Barcode.objects.select_related("article").get(pk=barcode)
        except Barcode.DoesNotExist:
            raise WmsError("UNKNOWN_BARCODE", {"barcode": barcode}) from None

        # **The one `select_for_update` in this module**, and the reason is the
        # PostgreSQL move rather than a change of mind about locking.
        #
        # `new_qty` below is `position.qty_picked + code.multiplier` — a read,
        # then a write, with a BR-40 comparison in between. Under SQLite that
        # was safe for free: `transaction_mode = IMMEDIATE` (doc 02 §3.1) takes
        # the write lock as the transaction opens, so a second scan on the same
        # position waits at BEGIN. PostgreSQL has no such lock and runs READ
        # COMMITTED, so two scans arriving together would both read `qty_picked
        # = 0`, both pass BR-40, and both write 1 — **one scan silently lost**,
        # the position short by a box, and the picker looking at a screen that
        # agrees with neither the shelf nor the order.
        #
        # It cannot be ruled out by BR-02 either. One picker holds the position,
        # but one phone can send two scans faster than one round trip, and the
        # `client_uuid` index only catches a retry of the *same* scan.
        #
        # Django emits nothing for this on SQLite, so it costs the tests
        # (doc 02 §10, a real SQLite file) exactly nothing and changes no
        # behaviour there.
        # `of=("self",)` — the position row and nothing else. A bare
        # `select_for_update()` alongside `select_related` locks every row it
        # joins, so two pickers scanning two *different* positions of one order
        # would queue behind the same `orders` row for no reason, and BR-58's
        # box expansion would have them queueing behind an `articles` row too.
        position = (
            Position.objects.select_for_update(of=("self",))
            .select_related("order", "article")
            .get(pk=position_id)
        )

        if position.holder_id != user.id:
            raise WmsError("NOT_HOLDER")
        if code.article_id != position.article_id and not catalog_services.same_product(
            code.article_id, position.article_id
        ):
            # BR-03: a mismatched scan records nothing. Red flash, no state.
            #
            # BR-89 is the one exception, and it is not a loosening: the two
            # article numbers are one product, recorded as such by a manager.
            # Without it, a renumbering blocks every order line still naming the
            # old number while the boxes on the shelf scan as the new one — the
            # goods are right, the barcode is right, and the picker is told they
            # have the wrong product. The direct comparison runs first, so this
            # costs nothing until a product really has been renumbered.
            raise WmsError("WRONG_PRODUCT", {"scannedArticle": code.article_id})

        new_qty = position.qty_picked + code.multiplier  # BR-39: mixed pack sizes
        if new_qty > position.qty_required:
            # BR-40: the excess is named, not merely refused.
            raise WmsError(
                "OVER_QUANTITY",
                {
                    "multiplier": code.multiplier,
                    "qtyPicked": position.qty_picked,
                    "qtyRequired": position.qty_required,
                    "excess": new_qty - position.qty_required,
                },
            )

        scan = Scan.objects.create(
            position=position,
            user=user,
            barcode=code.pk,
            multiplier=code.multiplier,  # stored as applied
            qty_after=new_qty,
            client_uuid=key,
            # BR-51: stamped here, where it is a fact about this scan, rather
            # than re-derived later by comparing against a required quantity
            # that 1C can still move.
            completes_position=new_qty == position.qty_required,
        )

        position.qty_picked = new_qty
        if new_qty == position.qty_required:
            position.status = PositionStatus.COMPLETED
            position.holder = None  # clearing the holder releases the BR-02 lock
            position.completed_at = now()
        position.save(update_fields=["qty_picked", "status", "holder", "completed_at"])

        audit.record(
            "position",
            position.pk,
            "scanned",
            actor=user,
            detail={"barcode": code.pk, "multiplier": code.multiplier, "qtyAfter": new_qty},
        )

        order_completed = False
        if position.status == PositionStatus.COMPLETED:
            order = Order.objects.get(pk=position.order_id)
            order_services.refresh_completion(order, actor=user)
            order.refresh_from_db()
            order_completed = order.status == OrderStatus.COMPLETED

    return _scan_result(position, scan, order_completed=order_completed)


def _scan_result(position: Position, scan: Scan, *, order_completed: bool | None) -> dict:
    if order_completed is None:  # an idempotent replay, so re-read the truth
        position.refresh_from_db()
        order_completed = position.order.status == OrderStatus.COMPLETED
    return {
        "accepted": True,
        "multiplier": scan.multiplier,
        "qtyPicked": position.qty_picked,
        "qtyRequired": position.qty_required,
        "positionStatus": position.status,
        "orderCompleted": order_completed,
    }


# --------------------------------------------------------------------------
# Discrepancies — BR-15, BR-16, BR-18, BR-75, BR-76, BR-87
# --------------------------------------------------------------------------


def _void_scans(position: Position, reason: str, *, actor) -> int:
    """BR-75: reporting on a partly scanned position voids all of its scans.

    Scans are never deleted. "The picker scanned five and then reported a
    shortage" is exactly what a manager needs to reconstruct later, so the
    attempts stay in the record and `qty_picked` resets to zero.
    """
    stamped = now()
    live = list(position.scans.filter(voided_at__isnull=True))
    for scan in live:
        scan.voided_at = stamped
        scan.voided_reason = reason
        scan.save(update_fields=["voided_at", "voided_reason"])
    if live:
        audit.record(
            "position", position.pk, "scans_voided", actor=actor, detail={"count": len(live)}
        )
    return sum(scan.multiplier for scan in live)


@transaction.atomic
def report_not_found(user, position_id: int) -> dict:
    """Flow 4. BR-15: the position leaves the available pool."""
    return _report_discrepancy(
        user, position_id, DiscrepancyType.NOT_FOUND, PositionStatus.BLOCKED_NOT_FOUND, 0
    )


@transaction.atomic
def report_insufficient(user, position_id: int, qty_found: int) -> dict:
    """Flow 5. BR-18: the picker takes nothing and records the quantity found.

    **A shortage is fewer than the order needs**, which doc 01 Flow 5 states as
    plainly as it can: *an order needs 10 and the shelf holds 7*. Only the lower
    bound was checked, so 999 found against a line needing 2 was accepted,
    stored on the discrepancy, and forwarded to 1C as
    `quantityRequired: 2, quantityFound: 999` for an operator to act on — a
    typo on a phone keypad becoming a message to another company.

    The bound is the position's own required quantity, so it cannot live in the
    serializer; this is the last place that knows it before the number leaves
    the building. Fetched as one indexed value rather than the whole row,
    because `_report_discrepancy` loads the position properly a moment later.

    Equal counts as not-short too. If the shelf holds exactly what the order
    needs there is no shortage to report: the units are scanned, or — when they
    are there and the code will not read — a manager closes the position under
    BR-88.

    **And zero is not a shortage either — it is a not-found** (BR-15 against
    BR-18), which is the other end of the same range and was open for the same
    reason. Only negatives were refused, so "found 0 of 3" was accepted and
    landed in the manager's *insufficient* queue reading `Required 3 · Found 0`,
    where what actually happened belongs in the not-found one. An operator in 1C
    then corrects the wrong thing.

    `de38c19` closed this on the client, and a client-side guard is a courtesy
    rather than a rule: the endpoint is reachable without it. The two ends of
    the range are now checked in the same place, three lines apart, which is
    also the only way they stay in step.
    """
    if qty_found < 0:
        raise WmsError("VALIDATION_ERROR", {"fields": {"qtyFound": qty_found}})
    if qty_found == 0:
        raise WmsError("QTY_IS_ZERO")

    required = (
        Position.objects.filter(pk=position_id).values_list("qty_required", flat=True).first()
    )
    if required is None:
        raise WmsError("NOT_FOUND")
    if qty_found >= required:
        raise WmsError("QTY_NOT_SHORT", {"qtyRequired": required, "qtyFound": qty_found})

    return _report_discrepancy(
        user,
        position_id,
        DiscrepancyType.INSUFFICIENT_QTY,
        PositionStatus.BLOCKED_SHORT,
        qty_found,
    )


def _report_discrepancy(user, position_id: int, type_: str, blocked: str, qty_found: int) -> dict:
    position = Position.objects.select_related("order", "article").get(pk=position_id)
    if position.holder_id != user.id:
        raise WmsError("NOT_HOLDER")

    units_to_reshelve = _void_scans(position, reason=type_, actor=user)

    position.qty_picked = 0
    position.status = blocked
    position.holder = None  # the picker is free immediately
    position.claimed_at = None
    position.save(update_fields=["qty_picked", "status", "holder", "claimed_at"])

    discrepancy = Discrepancy.objects.create(
        position=position,
        order=position.order,
        type=type_,
        reported_by=user,
        qty_required=position.qty_required,
        qty_found=qty_found,
    )
    audit.record(
        "discrepancy",
        discrepancy.pk,
        "reported",
        actor=user,
        detail={"type": type_, "qtyFound": qty_found},
    )

    # BR-76: managers hear about discrepancies. BR-87 keeps 1C out of it until
    # a manager forwards, so nothing is enqueued here.
    notify.notify_managers(
        type=NotificationType.DISCREPANCY_REPORTED,
        title="შეუსაბამობა",
        body=f"{position.line_name} — {user.full_name} ({position.order.doc_number})",
        order=position.order,
    )

    return {
        "positionStatus": position.status,
        "scansVoided": units_to_reshelve,
        "issueId": discrepancy.pk,
        # BR-75: the response tells the picker how many units to put back.
        "message": (
            f"დააბრუნეთ {units_to_reshelve} ერთეული თაროზე."
            if units_to_reshelve
            else "პოზიცია დაბლოკილია."
        ),
        "pickerReleased": True,
    }


@transaction.atomic
def forward_discrepancy(discrepancy_id: int, comment: str, *, actor) -> Discrepancy:
    """BR-16, BR-87: the only path by which a discrepancy reaches 1C.

    The outbox event is written in the same transaction that sets `forwarded`,
    so a discrepancy can never read as forwarded while 1C was never told.
    """
    if not (comment or "").strip():
        raise WmsError("COMMENT_REQUIRED")

    # `position__article` for the same reason the list needs it: the row this
    # returns carries brand and article separately (BR-90).
    discrepancy = Discrepancy.objects.select_related(
        "position", "position__article", "order", "reported_by"
    ).get(pk=discrepancy_id)
    if discrepancy.status == DiscrepancyStatus.RESOLVED:
        # BR-17: resolution is automatic and final; forwarding after it is moot.
        raise WmsError("ALREADY_RESOLVED")

    # BR-87 permits forwarding again **after editing the comment** — a further
    # event, numbered in sequence. The same comment says nothing new, so it is
    # not a further event; it is the same one twice.
    #
    # Without this a manager tapping the button twice on a slow connection
    # queues two identical messages for 1C, and an operator sees the same
    # problem reported repeatedly with no way to tell which is current. It is
    # not hypothetical: this guard was added after a register showed one
    # discrepancy forwarded 58 times.
    if (
        discrepancy.status == DiscrepancyStatus.FORWARDED
        and (discrepancy.manager_comment or "").strip() == comment.strip()
    ):
        raise WmsError("COMMENT_UNCHANGED")

    discrepancy.manager_comment = comment.strip()
    discrepancy.status = DiscrepancyStatus.FORWARDED
    discrepancy.forwarded_at = now()
    discrepancy.forwarded_by = actor
    # BR-87: forwarding again after an edited comment emits a further event,
    # numbered in sequence, rather than colliding with the first.
    discrepancy.forward_count += 1
    discrepancy.save(
        update_fields=[
            "manager_comment",
            "status",
            "forwarded_at",
            "forwarded_by",
            "forward_count",
        ]
    )

    integration.enqueue_discrepancy_forwarded(discrepancy, actor)
    audit.record(
        "discrepancy",
        discrepancy.pk,
        "forwarded",
        actor=actor,
        detail={"forwardCount": discrepancy.forward_count},
    )
    return discrepancy


# --------------------------------------------------------------------------
# Return to shelf — BR-19, BR-49
# --------------------------------------------------------------------------


# Which reasons put units on a shelf that 1C does not know it has, and therefore
# credit its stock when the shelving is done (BR-26, BR-93).
#
# **Membership is the whole rule, so it is a named set rather than a chain of
# `or`.** The other reasons are 1C reducing an order it had already sent us:
# those units never left 1C's ledger, so crediting them would invent stock. A
# reason added to `ReturnReason` and forgotten here therefore fails safe — it
# tells 1C nothing — which is the direction to fail in.
CREDITS_ONEC_ON_SHELVING = frozenset(
    {ReturnReason.GOOD_RETURN, ReturnReason.NOT_FLAWED_RETURN}
)


def open_return_tasks():
    """BR-49: open to any picker, so there is no team filter here on purpose."""
    return (
        ReturnToShelfTask.objects.filter(status=ReturnTaskStatus.PENDING)
        .select_related("order", "article")
        .order_by("created_at")
    )


@transaction.atomic
def complete_return_task(user, task_id: int) -> ReturnToShelfTask:
    """BR-19: no scan, and the quantity returns to available stock on completion.

    "Available" is derived (BR-22), so releasing the reservation is what
    restoring stock means here — the WMS holds no ledger to credit.
    """
    task = ReturnToShelfTask.objects.select_related("position").get(pk=task_id)
    if task.status == ReturnTaskStatus.DONE:
        return task
    task.status = ReturnTaskStatus.DONE
    task.returned_by = user
    task.returned_at = now()
    task.save(update_fields=["status", "returned_by", "returned_at"])

    # BR-26: a customer's good return only becomes stock 1C can sell once it is
    # physically on a shelf. Decided with the user against signalling it when the
    # return was taken, which would have made the unit orderable while it sat on
    # the counter — and sent a picker to a shelf that did not have it.
    #
    # Keyed on the task, so completing one twice cannot credit the stock twice.
    if task.reason in CREDITS_ONEC_ON_SHELVING:
        integration.enqueue_shelved_return(task)

    position = task.position
    # A reduced line can owe more than one return, so the position only reaches
    # RETURNED once nothing is left outstanding against it.
    if (
        position
        and position.status == PositionStatus.RETURN_TO_SHELF
        and not ReturnToShelfTask.objects.filter(
            position=position, status=ReturnTaskStatus.PENDING
        ).exists()
    ):
        position.status = PositionStatus.RETURNED
        position.qty_picked = 0
        position.save(update_fields=["status", "qty_picked"])

    audit.record("return_to_shelf", task.pk, "completed", actor=user)
    return task


# --------------------------------------------------------------------------
# Picker KPI — BR-34, BR-51
#
# This lives in `picking` rather than in `accounts` because it is answered
# entirely from `Scan` and `Position`. Keeping it here leaves `accounts` free of
# any upward import, which is what stops the cycle accounts -> picking ->
# notifications -> accounts from forming.
# --------------------------------------------------------------------------


def _completed_positions(user, since: date):
    """Positions this picker finished, counted by the scan that finished them.

    BR-51 counts **positions completed, not units**: a 10-unit position scores
    1. The completing picker is the one whose non-voided scan brought the count
    up to the required quantity — `Position.holder` is cleared on completion, so
    it cannot answer this.

    `Scan.completes_position` is stamped when that scan happens. It used to be
    re-derived as `qty_after == position.qty_required`, which compares a number
    frozen on the scan against one 1C can still move — so reducing a line on a
    finished order quietly took a position off the picker who finished it,
    months later. See the field's own note.

    The position's current status is deliberately not consulted either, and for
    the same reason: a position that reopens because 1C added work is new work
    for whoever picks it next, not an undoing of what this picker already did.
    """
    start, _ = business_day_bounds(since)
    return (
        Scan.objects.filter(
            user=user,
            voided_at__isnull=True,
            completes_position=True,
            scanned_at__gte=start,
        )
        .values("position_id")
        .distinct()
    )


def monthly_activity(user, months: int = 12) -> list[dict]:
    """One row per calendar month, newest first. BR-51.

    Raised by the user, who wanted a picker to be able to look back over their
    own months in their profile, and a manager to look back over somebody
    else's. Both read this; the difference is only who is allowed to ask.

    **Months with no work are included.** A gap in the list reads as data
    missing rather than as a month somebody was on holiday, and the zero is the
    honest answer either way.

    Counted the same way as the live figures — positions finished, not units
    (BR-51) — so the numbers a picker sees on their profile add up to the ones
    on their order list, which they will check.

    Grouped in Python rather than by the database. SQLite's date functions
    cannot express the Tbilisi business day (BR-50), and getting the month
    boundary wrong by four hours would file every late evening under the wrong
    month. There are at most a few thousand positions a year per picker, so the
    cost is nothing and the correctness is free.
    """
    if months < 1:
        return []

    today = business_date()
    # The first day of the earliest month asked for.
    first_month = today.replace(day=1)
    for _ in range(months - 1):
        first_month = (first_month - timedelta(days=1)).replace(day=1)

    start, _ = business_day_bounds(first_month)
    rows = (
        Scan.objects.filter(
            user=user,
            voided_at__isnull=True,
            completes_position=True,
            scanned_at__gte=start,
        )
        .values("position_id", "scanned_at")
        .distinct()
    )

    counted: dict[str, set[int]] = {}
    for row in rows:
        # The Tbilisi calendar month the scan falls in (BR-50), not the UTC one.
        month = business_date(row["scanned_at"]).strftime("%Y-%m")
        counted.setdefault(month, set()).add(row["position_id"])

    out = []
    cursor = today.replace(day=1)
    for _ in range(months):
        key = cursor.strftime("%Y-%m")
        out.append({"month": key, "completed": len(counted.get(key, ()))})
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    return out


def _stat_windows() -> dict[str, date]:
    """The three periods BR-51 counts over, all of them **calendar** periods.

    Corrected after the user asked what "week" meant: it was the last seven
    days, rolling, so a Monday morning still counted most of the previous week's
    work and the number quietly shrank as the week went on. A picker comparing
    themselves to a colleague, or to their own last week, was comparing two
    different seven-day windows.

    Monday, on the user's instruction. `weekday()` is 0 for Monday, so
    subtracting it lands on the Monday of the week the day belongs to — and the
    Tbilisi business date (BR-50) is what decides which day that is, so an order
    finished at 01:00 on Monday belongs to the week that has just started rather
    than the one that just ended.
    """
    today = business_date()
    return {
        "today": today,
        "week": today - timedelta(days=today.weekday()),
        "month": today.replace(day=1),
    }


def picker_stats(user) -> dict:
    """Today, over 7 days, and this month — doc 01 §"Picker KPI"."""
    return {
        label: _completed_positions(user, since).count()
        for label, since in _stat_windows().items()
    }


def picker_discrepancy_stats(user) -> dict:
    """How often this picker raises a problem. Doc 01 §14, doc 05 §3.7.

    Counted over the same three windows as BR-51's positions, so the two read
    side by side: "eleven positions today, two problems" is a sentence a manager
    can act on, where either number alone is not.

    **This is one of the signals that carries real information**, and doc 01 §14
    is explicit about why: BR-03 makes a wrong pick impossible, so a mis-pick
    rate reads zero by construction and would be misleading to display. What is
    left is discrepancy frequency, time per position, and force-release
    frequency.
    """
    from apps.picking.models import Discrepancy

    return {
        label: Discrepancy.objects.filter(
            reported_by=user, reported_at__gte=business_day_bounds(since)[0]
        ).count()
        for label, since in _stat_windows().items()
    }


def picker_timing(user, *, sample: int = 50) -> dict:
    """How long this picker takes over a position. Doc 01 §14, R-12.

    Measured from the claim to the completing scan, over their last `sample`
    finished positions. The completing picker is identified the same way BR-51
    counts them — by the non-voided scan that brought the count up to the
    required quantity — because `Position.holder` is cleared on completion.

    **Median rather than mean**, because one position picked either side of a
    lunch break would drag an average somewhere meaningless and stay there for
    fifty more.

    `fastest` is here for R-12, and it is the uncomfortable one. Every bottle of
    a product carries the same barcode, so scanning one bottle seven times
    produces exactly the same data as scanning seven bottles — the system
    guarantees the right *product*, never the counted *quantity*. Implausibly
    fast is the only detectable signal, and it is a prompt to go and look, not a
    verdict: a one-unit position genuinely is quick.

    Manually completed positions fall out on their own, since nobody scanned
    them (BR-88).
    """
    finished = (
        Scan.objects.filter(
            user=user,
            voided_at__isnull=True,
            completes_position=True,
        )
        .values_list("position_id", flat=True)
        .distinct()
    )
    rows = (
        Position.objects.filter(
            pk__in=list(finished),
            claimed_at__isnull=False,
            completed_at__isnull=False,
        )
        .order_by("-completed_at")
        .values_list("claimed_at", "completed_at")[:sample]
    )

    seconds = sorted(
        int((done - claimed).total_seconds())
        for claimed, done in rows
        # A position completed before it was claimed is not a fast picker; it is
        # a reassignment or a clock, and averaging it in would be a lie.
        if done > claimed
    )
    if not seconds:
        return {"medianSeconds": None, "fastestSeconds": None, "sample": 0}

    middle = len(seconds) // 2
    median = (
        seconds[middle]
        if len(seconds) % 2
        else (seconds[middle - 1] + seconds[middle]) // 2
    )
    return {"medianSeconds": median, "fastestSeconds": seconds[0], "sample": len(seconds)}


def picker_stats_for(users) -> dict[int, dict]:
    """The same figures for many pickers, in three queries rather than three each.

    The manager's picker list called `picker_stats` per person, so a team of
    eight cost 24 COUNT queries on an endpoint polled every 10 seconds. Counting
    grouped by picker collapses that to one query per window.
    """
    users = list(users)
    ids = [u.pk for u in users]
    stats = {uid: dict.fromkeys(_stat_windows(), 0) for uid in ids}
    if not ids:
        return stats

    for label, since in _stat_windows().items():
        start, _ = business_day_bounds(since)
        rows = (
            Scan.objects.filter(
                user_id__in=ids,
                voided_at__isnull=True,
                completes_position=True,
                scanned_at__gte=start,
            )
            .values("user_id")
            .annotate(completed=Count("position_id", distinct=True))
        )
        for row in rows:
            stats[row["user_id"]][label] = row["completed"]
    return stats


def held_positions_for(users) -> dict[int, dict | None]:
    """The BR-02 lock banner for many pickers in one query.

    `User.held_position` is a per-user lookup; the manager dashboard called it
    once per picker on an endpoint polled every 3 seconds.
    """
    ids = [u.pk for u in users]
    if not ids:
        return {}
    held = (
        Position.objects.filter(holder_id__in=ids, status=PositionStatus.PENDING)
        .select_related("order")
    )
    # `claimedAt` is added here rather than in `Position.summary()`: doc 05 §3.3
    # needs it to highlight a position held over fifteen minutes, and the
    # picker's own lock banner (doc 05 §2.4) has no use for it. A field nothing
    # reads is a field that drifts.
    return {p.holder_id: {**p.summary(), "claimedAt": iso(p.claimed_at)} for p in held}
