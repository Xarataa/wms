"""Picking rules, one test named for each. Doc 02 §10.

*A rule with no test is not implemented.*
"""

import pytest

from apps.catalog.models import Article, Department
from apps.common.errors import WmsError
from apps.integration.models import OutboxEvent
from apps.orders.models import Order, Position, PositionStatus, Scan
from apps.picking import services
from apps.picking.models import Discrepancy, DiscrepancyStatus, DiscrepancyType
from tests.conftest import new_uuid

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------
# Claiming
# --------------------------------------------------------------------------


def test_br01_claimed_position_stays_visible_and_locked_to_others(
    position, clocked_in, second_oils_picker
):
    services.claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.claim_position(second_oils_picker, position.pk)

    assert caught.value.code == "POSITION_ALREADY_HELD"
    # The name is what lets the UI show "Collecting by …" rather than a blank refusal.
    assert caught.value.details["holderName"] == clocked_in.full_name
    position.refresh_from_db()
    assert position.status == PositionStatus.PENDING


def test_br02_picker_holds_at_most_one_pending_position(
    order, position, clocked_in, oil_article, parts_article
):
    other_article = Article.objects.create(
        article="151792", name="CASTROL - 05W30 - EDGE - 4X4ლ", department=Department.OILS
    )
    from apps.catalog.models import Barcode

    Barcode.objects.create(barcode="4620000000100", article=other_article, multiplier=1)
    second = Position.objects.create(
        order=order,
        article=other_article,
        line_name=other_article.name,
        department=Department.OILS,
        qty_required=3,
    )

    services.claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.claim_position(clocked_in, second.pk)

    assert caught.value.code == "PICKER_ALREADY_HOLDING"
    assert caught.value.details["heldPosition"]["positionId"] == position.pk


def test_br12_position_routes_by_article_department(position, parts_picker):
    from apps.accounts.services import clock_in

    clock_in(parts_picker)

    with pytest.raises(WmsError) as caught:
        services.claim_position(parts_picker, position.pk)

    assert caught.value.code == "WRONG_DEPARTMENT"


def test_br12_both_department_is_claimable_by_either_team(order, oil_article, parts_picker):
    from apps.accounts.services import clock_in
    from apps.catalog.models import Barcode

    shared = Article.objects.create(
        article="TYR-1955", name="საბურავი - MICHELIN", department=Department.BOTH
    )
    Barcode.objects.create(barcode="4620000000200", article=shared, multiplier=1)
    position = Position.objects.create(
        order=order,
        article=shared,
        line_name=shared.name,
        department=Department.BOTH,
        qty_required=2,
    )
    clock_in(parts_picker)

    claimed = services.claim_position(parts_picker, position.pk)
    assert claimed.status == PositionStatus.PENDING


def test_br13_assignment_blocks_a_different_picker(
    order, position, clocked_in, second_oils_picker
):
    from apps.orders.services import assign_order

    assign_order(order, second_oils_picker, actor=second_oils_picker)

    with pytest.raises(WmsError) as caught:
        services.claim_position(clocked_in, position.pk)

    assert caught.value.code == "ORDER_ASSIGNED_TO_OTHER"
    assert caught.value.details["assignedTo"] == second_oils_picker.full_name


def test_br13_assignment_leaves_the_other_teams_items_alone(
    order, oil_article, parts_article, second_oils_picker, parts_picker
):
    """BR-13: assignment reserves what the assignee can pick, and no more.

    The rule the documents state — routing survives assignment — has a
    consequence nobody had written down: a mixed order handed to an oils picker
    must leave its parts positions with the parts team. Locking those too would
    make them unpickable by anybody, and BR-48 makes order completion depend on
    every department, so the order could never finish.
    """
    from apps.accounts.services import clock_in
    from apps.orders.services import assign_order

    parts_position = Position.objects.create(
        order=order,
        article=parts_article,
        line_name=parts_article.name,
        department=Department.PARTS,
        qty_required=1,
    )
    assign_order(order, second_oils_picker, actor=second_oils_picker)
    clock_in(parts_picker)

    claimed = services.claim_position(parts_picker, parts_position.pk)

    assert claimed.status == PositionStatus.PENDING
    assert claimed.holder_id == parts_picker.pk


def test_br13_a_shared_position_goes_with_the_assignee(
    order, parts_article, second_oils_picker, parts_picker
):
    """A `both` position is inside either team's reach, so it is inside the
    assignee's — and stays theirs even against the other team."""
    from apps.accounts.services import clock_in
    from apps.orders.services import assign_order

    shared = Position.objects.create(
        order=order,
        article=parts_article,
        line_name=parts_article.name,
        department=Department.BOTH,
        qty_required=1,
    )
    assign_order(order, second_oils_picker, actor=second_oils_picker)
    clock_in(parts_picker)

    with pytest.raises(WmsError) as caught:
        services.claim_position(parts_picker, shared.pk)

    assert caught.value.code == "ORDER_ASSIGNED_TO_OTHER"


def test_br74_assigning_mid_pick_takes_the_position_back(
    order, position, clocked_in, second_oils_picker
):
    """Raised by the user, 24 August 2026: they reassigned an order whose
    position a colleague was holding, and the colleague went on holding it —
    two people owning one piece of work, with the app agreeing with both.
    """
    from apps.orders.services import assign_order

    services.claim_position(clocked_in, position.pk)
    assert position.__class__.objects.get(pk=position.pk).holder_id == clocked_in.pk

    assign_order(order, second_oils_picker, actor=second_oils_picker)

    position.refresh_from_db()
    assert position.holder_id is None
    assert position.status == PositionStatus.VACANT
    # BR-02's lock lifts with it, so they are free to take other work.
    assert clocked_in.held_position is None


def test_br74_a_taken_back_position_keeps_its_scans(
    order, position, clocked_in, second_oils_picker
):
    """Like a force-release (BR-06), this voids nothing. The units are off the
    shelf and staying with the order; the next picker continues the count."""
    from apps.orders.services import assign_order

    services.claim_position(clocked_in, position.pk)
    services.record_scan(clocked_in, position.pk, "4620000000029", new_uuid())

    assign_order(order, second_oils_picker, actor=second_oils_picker)

    position.refresh_from_db()
    assert position.qty_picked == 4
    assert position.scans.filter(voided_at__isnull=True).count() == 1


def test_br74_unassigning_takes_nobody_off_their_work(
    order, position, clocked_in, second_oils_picker
):
    """Reopening an order to everybody is not a reason to interrupt the person
    already picking it."""
    from apps.orders.services import assign_order

    assign_order(order, clocked_in, actor=second_oils_picker)
    services.claim_position(clocked_in, position.pk)

    assign_order(order, None, actor=second_oils_picker)

    position.refresh_from_db()
    assert position.holder_id == clocked_in.pk


def test_br74_assigning_to_the_holder_changes_nothing(
    order, position, clocked_in, second_oils_picker
):
    from apps.orders.services import assign_order

    services.claim_position(clocked_in, position.pk)

    assign_order(order, clocked_in, actor=second_oils_picker)

    position.refresh_from_db()
    assert position.holder_id == clocked_in.pk
    assert position.status == PositionStatus.PENDING


def test_br74_the_picker_is_told_their_position_was_taken(
    order, position, clocked_in, second_oils_picker
):
    """They may be standing at a shelf holding the goods. A banner that simply
    vanishes is how a picker concludes the app is broken."""
    from apps.notifications.models import Notification
    from apps.orders.services import assign_order

    services.claim_position(clocked_in, position.pk)

    assign_order(order, second_oils_picker, actor=second_oils_picker)

    assert Notification.objects.filter(user=clocked_in).exists()


def test_br61_position_without_a_barcode_cannot_be_claimed(order, clocked_in):
    bare = Article.objects.create(
        article="NEW-001", name="ახალი პროდუქტი", department=Department.OILS
    )
    position = Position.objects.create(
        order=order,
        article=bare,
        line_name=bare.name,
        department=Department.OILS,
        qty_required=1,
    )

    with pytest.raises(WmsError) as caught:
        services.claim_position(clocked_in, position.pk)

    assert caught.value.code == "NO_BARCODES"


def test_br06_only_a_person_releases_a_position(position, clocked_in, manager):
    services.claim_position(clocked_in, position.pk)

    services.force_release(position.pk, actor=manager)

    position.refresh_from_db()
    assert position.status == PositionStatus.VACANT
    assert position.holder_id is None
    # Force-release voids nothing — it only clears the holder.
    assert position.qty_picked == 0


def test_br06_force_release_refuses_a_position_nobody_is_holding(
    order, position, clocked_in, manager, oil_article
):
    """BR-06 describes one transition: somebody is holding this, and a manager
    takes it off them. There was no status check at all.

    On a completed position it produced a row that was vacant on an order still
    reading `completed`, with `qty_picked` already at `qty_required` — so every
    later scan was refused as over-quantity (BR-40). Claimable, unpickable, and
    on an order the warehouse believed had gone out.
    """
    from apps.orders.models import OrderStatus

    services.claim_position(clocked_in, position.pk)
    for _ in range(position.qty_required):
        services.record_scan(clocked_in, position.pk, "4620000000012", new_uuid())

    position.refresh_from_db()
    order.refresh_from_db()
    assert position.status == PositionStatus.COMPLETED
    assert order.status == OrderStatus.COMPLETED

    with pytest.raises(WmsError) as caught:
        services.force_release(position.pk, actor=manager)

    assert caught.value.code == "POSITION_NOT_CLAIMABLE"
    position.refresh_from_db()
    order.refresh_from_db()
    assert position.status == PositionStatus.COMPLETED
    assert order.status == OrderStatus.COMPLETED, "the order stays collected"


def test_br06_a_cancelled_order_leaves_nothing_to_force_release(
    order, position, clocked_in, manager
):
    """Pins the invariant that lets `force_release` carry one status check.

    BR-63 deletion leaves every position either deleted or in a return state, so
    the pending check already refuses a cancelled order and a second
    `is_deleted` check could never fire. If deletion ever stops holding that,
    this fails rather than the guard quietly going missing.
    """
    from apps.orders.services import delete_order

    services.claim_position(clocked_in, position.pk)
    delete_order(order.doc_year, order.doc_number)

    position.refresh_from_db()
    assert position.status != PositionStatus.PENDING, "deletion released the holder"

    with pytest.raises(WmsError) as caught:
        services.force_release(position.pk, actor=manager)

    assert caught.value.code == "POSITION_NOT_CLAIMABLE"


# --------------------------------------------------------------------------
# Scanning
# --------------------------------------------------------------------------


def test_br03_a_mismatched_scan_records_nothing(position, clocked_in, parts_article):
    services.claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.record_scan(clocked_in, position.pk, "5901234123457", new_uuid())

    assert caught.value.code == "WRONG_PRODUCT"
    position.refresh_from_db()
    assert position.qty_picked == 0
    assert Scan.objects.count() == 0


def test_br03_quantity_rises_only_through_scanning(position, clocked_in):
    services.claim_position(clocked_in, position.pk)
    result = services.record_scan(clocked_in, position.pk, "4620000000012", new_uuid())
    assert result["qtyPicked"] == 1


def test_br39_unit_and_pack_scans_mix_freely(position, clocked_in):
    services.claim_position(clocked_in, position.pk)

    services.record_scan(clocked_in, position.pk, "4620000000036", new_uuid())  # not yet
    position.refresh_from_db()
    assert position.qty_picked == 12
    assert position.status == PositionStatus.COMPLETED


def test_br39_mixed_multipliers_reach_the_required_quantity(order, position, clocked_in):
    # BR-45 keeps one position per article, so the quantity moves rather than
    # a second row appearing.
    position.qty_required = 9
    position.save(update_fields=["qty_required"])
    services.claim_position(clocked_in, position.pk)

    services.record_scan(clocked_in, position.pk, "4620000000029", new_uuid())  # 4
    services.record_scan(clocked_in, position.pk, "4620000000029", new_uuid())  # 8
    result = services.record_scan(clocked_in, position.pk, "4620000000012", new_uuid())  # 9

    assert result["qtyPicked"] == 9
    assert result["positionStatus"] == PositionStatus.COMPLETED


def test_br40_rejects_pack_exceeding_required_quantity(order, oil_article, clocked_in):
    """An order for 12 refused a 20-box, and the message names the excess."""
    from apps.catalog.models import Barcode

    Barcode.objects.create(barcode="4620000000043", article=oil_article, multiplier=20)
    position = order.positions.first()
    services.claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.record_scan(clocked_in, position.pk, "4620000000043", new_uuid())

    assert caught.value.code == "OVER_QUANTITY"
    assert caught.value.details["excess"] == 8
    assert "8" in caught.value.message
    assert "8" in caught.value.message_ka
    position.refresh_from_db()
    assert position.qty_picked == 0


def test_br40_check_constraint_refuses_an_overpicked_row(position):
    """The database backs the service up, so a defective service cannot persist one."""
    from django.db.utils import IntegrityError

    position.qty_picked = position.qty_required + 1
    with pytest.raises(IntegrityError):
        position.save(update_fields=["qty_picked"])


def test_unknown_barcode_is_rejected(position, clocked_in):
    services.claim_position(clocked_in, position.pk)
    with pytest.raises(WmsError) as caught:
        services.record_scan(clocked_in, position.pk, "0000000000000", new_uuid())
    assert caught.value.code == "UNKNOWN_BARCODE"


def test_not_holder_cannot_scan(position, clocked_in, second_oils_picker):
    services.claim_position(clocked_in, position.pk)
    with pytest.raises(WmsError) as caught:
        services.record_scan(second_oils_picker, position.pk, "4620000000012", new_uuid())
    assert caught.value.code == "NOT_HOLDER"


def test_scan_retry_with_the_same_uuid_counts_once(position, clocked_in):
    """Doc 02 §9.1: a retry after a lost response must not count twice."""
    services.claim_position(clocked_in, position.pk)
    key = new_uuid()

    first = services.record_scan(clocked_in, position.pk, "4620000000029", key)
    second = services.record_scan(clocked_in, position.pk, "4620000000029", key)

    assert first["qtyPicked"] == second["qtyPicked"] == 4
    assert Scan.objects.count() == 1


def test_br05_order_completes_when_every_position_completes(position, clocked_in):
    services.claim_position(clocked_in, position.pk)
    result = services.record_scan(clocked_in, position.pk, "4620000000036", new_uuid())

    assert result["orderCompleted"] is True
    order = Order.objects.get(pk=position.order_id)
    assert order.status == "completed"
    assert order.completed_at is not None


def test_br48_completion_needs_all_departments(order, position, parts_article, clocked_in):
    """A picker's own share finishing is not the order finishing."""
    Position.objects.create(
        order=order,
        article=parts_article,
        line_name=parts_article.name,
        department=Department.PARTS,
        qty_required=1,
    )
    services.claim_position(clocked_in, position.pk)
    result = services.record_scan(clocked_in, position.pk, "4620000000036", new_uuid())

    assert result["orderCompleted"] is False
    order.refresh_from_db()
    assert order.status == "active"


def test_br02_lock_releases_when_the_position_completes(position, clocked_in):
    services.claim_position(clocked_in, position.pk)
    services.record_scan(clocked_in, position.pk, "4620000000036", new_uuid())

    assert clocked_in.held_position is None


# --------------------------------------------------------------------------
# Discrepancies
# --------------------------------------------------------------------------


def test_br15_not_found_takes_the_position_out_of_the_pool(
    position, clocked_in, second_oils_picker
):
    services.claim_position(clocked_in, position.pk)
    services.report_not_found(clocked_in, position.pk)

    position.refresh_from_db()
    assert position.status == PositionStatus.BLOCKED_NOT_FOUND
    with pytest.raises(WmsError) as caught:
        services.claim_position(second_oils_picker, position.pk)
    assert caught.value.code == "POSITION_NOT_CLAIMABLE"


def test_br18_insufficient_takes_nothing_and_records_what_was_found(position, clocked_in):
    services.claim_position(clocked_in, position.pk)
    result = services.report_insufficient(clocked_in, position.pk, 7)

    position.refresh_from_db()
    assert position.status == PositionStatus.BLOCKED_SHORT
    assert position.qty_picked == 0  # partial picking is not permitted
    discrepancy = Discrepancy.objects.get(pk=result["issueId"])
    assert discrepancy.qty_found == 7
    assert discrepancy.qty_required == 12


def test_br75_reporting_voids_partial_scans_and_names_the_units_to_reshelve(
    position, clocked_in
):
    services.claim_position(clocked_in, position.pk)
    services.record_scan(clocked_in, position.pk, "4620000000029", new_uuid())  # 4
    services.record_scan(clocked_in, position.pk, "4620000000012", new_uuid())  # 5

    result = services.report_insufficient(clocked_in, position.pk, 7)

    assert result["scansVoided"] == 5
    assert "5" in result["message"]
    assert result["pickerReleased"] is True
    position.refresh_from_db()
    assert position.qty_picked == 0
    # Scans are never deleted — the attempt stays in the record.
    assert Scan.objects.filter(position=position).count() == 2
    assert Scan.objects.filter(voided_at__isnull=False).count() == 2


def test_br04_picker_is_free_immediately_after_reporting(position, clocked_in):
    services.claim_position(clocked_in, position.pk)
    services.report_not_found(clocked_in, position.pk)
    assert clocked_in.held_position is None


def test_br16_forwarding_requires_a_comment(position, clocked_in, manager):
    services.claim_position(clocked_in, position.pk)
    result = services.report_not_found(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.forward_discrepancy(result["issueId"], "   ", actor=manager)

    assert caught.value.code == "COMMENT_REQUIRED"


def test_br16_forwarding_enqueues_the_1c_event_in_the_same_transaction(
    position, clocked_in, manager
):
    from apps.integration.models import OutboxEvent

    services.claim_position(clocked_in, position.pk)
    result = services.report_insufficient(clocked_in, position.pk, 7)

    services.forward_discrepancy(
        result["issueId"], "Only 7 on the shelf. Reduce the line.", actor=manager
    )

    event = OutboxEvent.objects.get(event_type="discrepancy_forwarded")
    assert event.payload["line"]["article"] == position.article.article
    assert event.payload["line"]["brand"] == position.article.brand
    assert event.payload["line"]["quantityFound"] == 7
    assert event.payload["problem"] == DiscrepancyType.INSUFFICIENT_QTY
    assert event.payload["managerComment"].startswith("Only 7")


def test_br87_a_picker_report_alone_never_reaches_1c(position, clocked_in):
    """The manager is a filter, not a relay."""
    from apps.integration.models import OutboxEvent

    services.claim_position(clocked_in, position.pk)
    services.report_not_found(clocked_in, position.pk)

    assert OutboxEvent.objects.filter(event_type="discrepancy_forwarded").count() == 0


def test_br87_forwarding_again_emits_a_further_numbered_event(position, clocked_in, manager):
    from apps.integration.models import OutboxEvent

    services.claim_position(clocked_in, position.pk)
    result = services.report_not_found(clocked_in, position.pk)

    services.forward_discrepancy(result["issueId"], "first note", actor=manager)
    services.forward_discrepancy(result["issueId"], "corrected note", actor=manager)

    keys = set(
        OutboxEvent.objects.filter(event_type="discrepancy_forwarded").values_list(
            "idempotency_key", flat=True
        )
    )
    assert keys == {
        f"discrepancy-{result['issueId']}-forward-1",
        f"discrepancy-{result['issueId']}-forward-2",
    }


def test_br17_a_manager_cannot_close_a_discrepancy_by_hand():
    """There is no such service function, and no such endpoint.

    Resolution has exactly one path — `_resolve_discrepancies_for`, driven by an
    incoming 1C order update — which is what BR-17 asks for.
    """
    assert not hasattr(services, "resolve_discrepancy")
    assert not hasattr(services, "close_discrepancy")


def test_br17_discrepancy_resolves_when_the_order_update_arrives(
    order, position, clocked_in, oil_article
):
    from apps.orders.services import apply_order_payload
    from tests.conftest import line, onec_order

    services.claim_position(clocked_in, position.pk)
    result = services.report_insufficient(clocked_in, position.pk, 7)

    apply_order_payload(
        onec_order(
            doc_number=order.doc_number,
            lines=[line(oil_article.article, oil_article.name, 7)],
        )
    )

    discrepancy = Discrepancy.objects.get(pk=result["issueId"])
    assert discrepancy.status == DiscrepancyStatus.RESOLVED
    assert discrepancy.resolved_by_source == "1c_update"
    position.refresh_from_db()
    # The corrected line still carries work, so it returns to the pool.
    assert position.status == PositionStatus.VACANT
    assert position.qty_required == 7


def test_br17_an_update_to_another_line_leaves_this_discrepancy_open(
    order, position, clocked_in, oil_article, parts_article
):
    """BR-17 resolves on **the matching** update, and matching is the whole of it.

    Every open discrepancy on the order used to be resolved by any update at
    all. A price change on the parts line closed the oils line's not-found
    report: out of the manager's queue, position back to `vacant`, and the next
    picker sent to a shelf where the goods still were not. BR-15 exists to keep
    it out of the pool until somebody has actually fixed it.
    """
    from apps.orders.models import Position
    from apps.orders.services import apply_order_payload
    from tests.conftest import line, onec_order

    apply_order_payload(
        onec_order(
            doc_number=order.doc_number,
            lines=[
                line(oil_article.article, oil_article.name, 12),
                line(parts_article.article, parts_article.name, 2),
            ],
        )
    )
    services.claim_position(clocked_in, position.pk)
    result = services.report_not_found(clocked_in, position.pk)

    # 1C changes the *other* line, and nothing about this one.
    apply_order_payload(
        onec_order(
            doc_number=order.doc_number,
            lines=[
                line(oil_article.article, oil_article.name, 12),
                line(parts_article.article, parts_article.name, 5),
            ],
        )
    )

    discrepancy = Discrepancy.objects.get(pk=result["issueId"])
    assert discrepancy.status == DiscrepancyStatus.OPEN
    assert Position.objects.get(pk=position.pk).status == PositionStatus.BLOCKED_NOT_FOUND


def test_br17_re_applying_an_unchanged_payload_resolves_nothing(
    order, position, clocked_in, oil_article
):
    """BR-65 re-applies an unchanged order by design — `ResyncView`, and
    `reconcile_orders --resync`. Neither is 1C changing anything, so neither may
    empty the manager's open-issue queue."""
    from apps.orders.services import apply_order_payload
    from tests.conftest import line, onec_order

    services.claim_position(clocked_in, position.pk)
    result = services.report_insufficient(clocked_in, position.pk, 7)

    payload = onec_order(
        doc_number=order.doc_number,
        lines=[line(oil_article.article, oil_article.name, 12)],
    )
    apply_order_payload(payload)
    apply_order_payload(payload)

    assert Discrepancy.objects.get(pk=result["issueId"]).status == DiscrepancyStatus.OPEN


# --------------------------------------------------------------------------
# Return to shelf
# --------------------------------------------------------------------------


def test_br49_return_tasks_are_open_to_any_team(order, position, parts_picker, oil_article):
    from apps.accounts.services import clock_in
    from apps.picking.models import ReturnReason, ReturnToShelfTask

    task = ReturnToShelfTask.objects.create(
        order=order,
        position=position,
        article=oil_article,
        item_name=oil_article.name,
        qty=3,
        reason=ReturnReason.QTY_REDUCED,
    )
    clock_in(parts_picker)

    # A parts picker completing an oils return is the point of BR-49.
    done = services.complete_return_task(parts_picker, task.pk)
    assert done.status == "done"
    assert done.returned_by_id == parts_picker.pk


def test_br19_return_task_completes_with_no_scan(order, position, clocked_in, oil_article):
    from apps.picking.models import ReturnReason, ReturnToShelfTask

    task = ReturnToShelfTask.objects.create(
        order=order,
        position=position,
        article=oil_article,
        item_name=oil_article.name,
        qty=2,
        reason=ReturnReason.LINE_REMOVED,
    )
    position.status = PositionStatus.RETURN_TO_SHELF
    position.qty_picked = 2
    position.save(update_fields=["status", "qty_picked"])

    services.complete_return_task(clocked_in, task.pk)

    position.refresh_from_db()
    assert position.status == PositionStatus.RETURNED
    assert Scan.objects.count() == 0


# --------------------------------------------------------------------------
# BR-87 and accidental duplicates — added 22 August 2026
# --------------------------------------------------------------------------


@pytest.fixture
def reported_discrepancy(position, clocked_in):
    """One shortage a picker raised, sitting open in a manager's queue.

    Raised through the service so BR-18 really runs: the picker takes nothing
    and records what was on the shelf.
    """
    services.claim_position(clocked_in, position.pk)
    # The service returns the response shape, not the row — the discrepancy it
    # created is the one thing in the table.
    services.report_insufficient(clocked_in, position.pk, 3)
    return Discrepancy.objects.get(position_id=position.pk)


def test_br87_forwarding_the_same_comment_twice_is_refused(manager, reported_discrepancy):
    """BR-87 permits forwarding again **after editing the comment**.

    The same comment says nothing new, so it is not a further event — it is the
    same one twice. A manager tapping the button again on a slow connection
    otherwise queues a duplicate for 1C, and the operator sees one problem
    reported repeatedly with no way to tell which message is current.

    Found in the register: one discrepancy showed 58 forwards, all identical.
    """
    services.forward_discrepancy(reported_discrepancy.pk, "შეასწორეთ რაოდენობა", actor=manager)

    with pytest.raises(WmsError) as caught:
        services.forward_discrepancy(
            reported_discrepancy.pk, "შეასწორეთ რაოდენობა", actor=manager
        )

    assert caught.value.code == "COMMENT_UNCHANGED"


def test_br87_the_same_comment_creates_no_second_event(manager, reported_discrepancy):
    """The count 1C sees is what matters. One message, not two."""
    services.forward_discrepancy(reported_discrepancy.pk, "შეასწორეთ", actor=manager)
    before = OutboxEvent.objects.filter(idempotency_key__startswith="discrepancy-").count()

    with pytest.raises(WmsError):
        services.forward_discrepancy(reported_discrepancy.pk, "შეასწორეთ", actor=manager)

    after = OutboxEvent.objects.filter(idempotency_key__startswith="discrepancy-").count()
    assert after == before


def test_br87_whitespace_alone_is_not_an_edit(manager, reported_discrepancy):
    """Trailing spaces are not new information for an operator."""
    services.forward_discrepancy(reported_discrepancy.pk, "შეასწორეთ", actor=manager)

    with pytest.raises(WmsError) as caught:
        services.forward_discrepancy(reported_discrepancy.pk, "  შეასწორეთ  ", actor=manager)

    assert caught.value.code == "COMMENT_UNCHANGED"


def test_br87_an_edited_comment_still_forwards_again(manager, reported_discrepancy):
    """The guard must not cost BR-87 what it is for: a corrected instruction has
    to reach the operator, as a distinct event."""
    services.forward_discrepancy(reported_discrepancy.pk, "შეასწორეთ რაოდენობა", actor=manager)

    updated = services.forward_discrepancy(
        reported_discrepancy.pk, "გააუქმეთ პოზიცია მთლიანად", actor=manager
    )

    assert updated.forward_count == 2
    assert updated.manager_comment == "გააუქმეთ პოზიცია მთლიანად"
    assert OutboxEvent.objects.filter(
        idempotency_key=f"discrepancy-{reported_discrepancy.pk}-forward-2"
    ).exists()


def test_br02_nothing_else_is_offered_while_a_picker_holds_a_position(
    order, position, clocked_in
):
    """BR-02 has to be visible, not only enforced.

    `claim_position` has always refused a second claim, so the rule was never
    breakable. What was missing is that the server still marked every other
    vacant position `claimable: true` while a picker was mid-pick — so the app
    drew a live Start button that answered with an error when a thumb landed on
    it. That reads as a broken app rather than as the rule the lock banner is on
    screen explaining at that very moment.
    """
    from apps.catalog.models import Barcode
    from apps.orders.serializers import order_detail

    other_article = Article.objects.create(
        article="151793", name="CASTROL - 10W40 - MAGNATEC", department=Department.OILS
    )
    Barcode.objects.create(barcode="4620000000117", article=other_article, multiplier=1)
    second = Position.objects.create(
        order=order,
        article=other_article,
        line_name=other_article.name,
        department=Department.OILS,
        qty_required=3,
    )

    def claimable_of(position_id: int) -> bool:
        rows = order_detail(order, user=clocked_in)["positions"]
        return next(row for row in rows if row["id"] == position_id)["claimable"]

    assert claimable_of(second.pk) is True

    services.claim_position(clocked_in, position.pk)
    assert claimable_of(second.pk) is False

    # And it comes back the moment they let go (BR-06).
    services.release_position(clocked_in, position.pk)
    assert claimable_of(second.pk) is True


# --------------------------------------------------------------------------
# Releasing — BR-06, and the count behind it
# --------------------------------------------------------------------------


def test_br06_releasing_counts_how_often_a_position_is_dropped(position, clocked_in):
    """Raised by the user, who asked whether releasing should be rate-limited.

    It is counted rather than capped. A cap earns nothing — BR-51 counts
    positions *finished*, so dropping one gains a picker nothing — and it could
    strand somebody: BR-04 refuses clock-out while a position is held, so a
    picker who had hit a daily limit could neither finish, release, nor go home.

    What the count answers is a different question: which *item* do people keep
    abandoning. That one is usually mislabelled, out of reach, or not where the
    system thinks it is.
    """
    assert position.release_count == 0

    services.claim_position(clocked_in, position.pk)
    services.release_position(clocked_in, position.pk)
    position.refresh_from_db()
    assert position.release_count == 1

    services.claim_position(clocked_in, position.pk)
    services.release_position(clocked_in, position.pk)
    position.refresh_from_db()
    assert position.release_count == 2

    # And nothing stops them taking it again, deliberately. A cap here is what
    # would strand a picker who cannot finish and cannot clock out (BR-04).
    services.claim_position(clocked_in, position.pk)
    position.refresh_from_db()
    assert position.status == PositionStatus.PENDING
    assert position.holder_id == clocked_in.pk


def test_a_managers_force_release_is_not_counted_as_a_drop(position, clocked_in, manager):
    """Force-release is somebody taking a position away, not a picker
    abandoning it. Counting it would blame the item for a manager's decision,
    and the dashboard already shows a position held too long."""
    services.claim_position(clocked_in, position.pk)

    services.force_release(position.pk, actor=manager)

    position.refresh_from_db()
    assert position.release_count == 0


def test_releasing_keeps_the_units_already_scanned(position, clocked_in):
    """Unlike a shortage or a not-found report (BR-75), releasing voids nothing.

    The picker has physically taken those units off the shelf and they stay with
    the order, so the next person continues from where this one stopped. The app
    warns before releasing when a count exists, because "leave the ones you have
    with the order" is what keeps that true.
    """
    services.claim_position(clocked_in, position.pk)
    services.record_scan(clocked_in, position.pk, "4620000000012", new_uuid())
    position.refresh_from_db()
    picked = position.qty_picked
    assert picked > 0

    services.release_position(clocked_in, position.pk)

    position.refresh_from_db()
    assert position.qty_picked == picked
    assert position.status == PositionStatus.VACANT


# --------------------------------------------------------------------------
# BR-51 — the periods the counters count over
# --------------------------------------------------------------------------


def test_br51_the_week_runs_from_monday_not_the_last_seven_days():
    """Raised by the user.

    A rolling seven-day window means a Monday morning still counts most of last
    week's work, and the number shrinks as the week goes on. Two pickers
    comparing figures, or one comparing themselves to last week, were comparing
    windows that did not line up with anything anybody says out loud.
    """
    from datetime import date
    from unittest.mock import patch

    from apps.picking.services import _stat_windows

    # A Thursday.
    with patch("apps.picking.services.business_date", return_value=date(2026, 8, 20)):
        windows = _stat_windows()

    assert windows["today"] == date(2026, 8, 20)
    assert windows["week"] == date(2026, 8, 17)  # the Monday of that week
    assert windows["month"] == date(2026, 8, 1)


def test_br51_monday_itself_starts_a_fresh_week():
    """The edge that a rolling window gets most obviously wrong: on Monday the
    count should be the day's own work, not six days of the week before."""
    from datetime import date
    from unittest.mock import patch

    from apps.picking.services import _stat_windows

    with patch("apps.picking.services.business_date", return_value=date(2026, 8, 17)):
        windows = _stat_windows()

    assert windows["week"] == date(2026, 8, 17)
    assert windows["week"] == windows["today"]


def test_the_monthly_history_counts_positions_by_calendar_month(clocked_in):
    """BR-51 over months, for the picker's profile and the manager's view of it.

    Raised by the user, who wanted a picker to look back over their own months
    and a manager to look back over somebody else's. Both read the same figures
    deliberately: a manager and a picker looking at the same month must see the
    same number, or the conversation starts with an argument about the number.
    """
    from apps.picking.services import monthly_activity

    months = monthly_activity(clocked_in, months=6)

    assert len(months) == 6
    # Newest first, and every month present — a gap would read as data missing
    # rather than as a month somebody was on holiday.
    assert months[0]["month"] > months[-1]["month"]
    assert all(set(m) == {"month", "completed"} for m in months)
    assert all(m["completed"] == 0 for m in months)


def test_a_completed_position_lands_in_this_month(position, clocked_in):
    from apps.common.timeutils import business_date
    from apps.picking.services import monthly_activity

    services.claim_position(clocked_in, position.pk)
    while True:
        services.record_scan(clocked_in, position.pk, "4620000000012", new_uuid())
        position.refresh_from_db()
        if position.status == PositionStatus.COMPLETED:
            break

    months = monthly_activity(clocked_in, months=3)

    assert months[0]["month"] == business_date().strftime("%Y-%m")
    assert months[0]["completed"] == 1
    assert sum(m["completed"] for m in months[1:]) == 0


def test_asking_for_no_months_returns_nothing_rather_than_failing(clocked_in):
    from apps.picking.services import monthly_activity

    assert monthly_activity(clocked_in, months=0) == []


# --------------------------------------------------------------------------
# A shortage is fewer than the order needs — BR-18
# --------------------------------------------------------------------------


def test_br18_a_shortage_cannot_be_more_than_the_order_needs(clocked_in, position):
    """Only the lower bound was checked.

    So 999 found against a line needing 12 was accepted, stored on the
    discrepancy, and forwarded to 1C as `quantityRequired: 12,
    quantityFound: 999` for an operator to act on — a keypad slip becoming a
    message to another company. Doc 01 Flow 5 states the rule as plainly as it
    can: an order needs 10 and the shelf holds 7.
    """
    services.claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.report_insufficient(clocked_in, position.pk, 999)

    assert caught.value.code == "QTY_NOT_SHORT"
    assert caught.value.details["qtyRequired"] == position.qty_required
    assert Discrepancy.objects.count() == 0
    position.refresh_from_db()
    assert position.status == PositionStatus.PENDING, "the picker still holds it"


def test_br18_one_unit_is_the_smallest_shortage_there_is(clocked_in, position):
    """The boundary the guard above must not have moved.

    Zero is refused; one is the smallest real shortage, and refusing it too
    would leave a picker who found a single bottle with nothing to report.
    """
    services.claim_position(clocked_in, position.pk)

    result = services.report_insufficient(clocked_in, position.pk, 1)

    assert result["positionStatus"] == PositionStatus.BLOCKED_SHORT
    assert Discrepancy.objects.get().qty_found == 1


def test_br18_finding_exactly_what_the_order_needs_is_not_a_shortage(clocked_in, position):
    """There is nothing short about it — the units are scanned, or a manager
    closes the position under BR-88 when the code will not read."""
    services.claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.report_insufficient(clocked_in, position.pk, position.qty_required)

    assert caught.value.code == "QTY_NOT_SHORT"


def test_br18_one_below_the_required_quantity_is_still_a_shortage(clocked_in, position):
    """The boundary in the direction that must keep working."""
    services.claim_position(clocked_in, position.pk)

    result = services.report_insufficient(clocked_in, position.pk, position.qty_required - 1)

    assert result["positionStatus"] == PositionStatus.BLOCKED_SHORT
    assert Discrepancy.objects.get().qty_found == position.qty_required - 1


def test_br15_finding_nothing_is_not_a_shortage(clocked_in, position):
    """**This test asserted the opposite until now, and the reason it gave has
    since stopped being true.**

    It read: *"Zero stays valid: the shelf was empty, and BR-15's not-found is a
    different report the picker may not have reached for."* That was a fair
    argument when nothing on the phone pointed at the other tab — refusing here
    would have left a picker holding a position with no way to report what they
    were looking at.

    `de38c19` changed the premise. The shortage tab now names the not-found tab
    in words the moment the count is zero, and disables Report until the number
    means something, so the picker is guided rather than stranded. What is left
    of the old behaviour is only the wrong outcome: `Required 3 · Found 0` in
    the manager's *insufficient* queue, and an operator correcting the wrong
    thing in 1C.
    """
    services.claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.report_insufficient(clocked_in, position.pk, 0)

    assert caught.value.code == "QTY_IS_ZERO"
    assert not Discrepancy.objects.exists(), "nothing is recorded"
