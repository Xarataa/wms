"""Order rules, one test named for each. Doc 02 §10."""

from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from apps.catalog.models import Article, Barcode, Department
from apps.common.errors import WmsError
from apps.common.timeutils import business_date
from apps.orders import services
from apps.orders.models import Channel, Order, Position, PositionStatus, Priority
from apps.picking.models import ReturnToShelfTask
from tests.conftest import line, new_uuid, onec_order

pytestmark = pytest.mark.django_db

OIL = ("151776", "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ")
PART = ("FOF-10091", "AMC - ფილტრი ზეთის - MB CLS")

# BR-90: what 1C sends on a line is an article number; what identifies a product
# here is the brand and that number together. They used to be the same string,
# which is exactly the confusion that let two manufacturers collapse into one
# catalogue row, so they are spelled apart.
OIL_KEY = "MOBIL~151776"
PART_KEY = "AMC~FOF-10091"


@pytest.fixture
def catalog(db):
    """Two articles with confirmed departments, so routing is not the variable."""
    oil = Article.objects.create(
        article=OIL[0], name=OIL[1], department=Department.OILS, department_reviewed=True
    )
    Barcode.objects.create(barcode="4620000000012", article=oil, multiplier=1)
    part = Article.objects.create(
        article=PART[0], name=PART[1], department=Department.PARTS, department_reviewed=True
    )
    Barcode.objects.create(barcode="5901234123457", article=part, multiplier=1)
    return {"oil": oil, "part": part}


# --------------------------------------------------------------------------
# Intake
# --------------------------------------------------------------------------


def test_br07_a_driver_name_means_distributor(catalog):
    order = services.apply_order_payload(
        onec_order(lines=[line(*OIL, 2)], driver_name="ლაშა ტესტაძე")
    )
    assert order.channel == Channel.DISTRIBUTOR


def test_br07_shop_agent_with_no_driver_means_shop(catalog):
    order = services.apply_order_payload(
        onec_order(
            doc_number="90001",
            lines=[line(*OIL, 2)],
            driver_name=None,
            sales_agent="მაღაზია1",
        )
    )
    assert order.channel == Channel.SHOP
    assert order.driver_name is None


def test_br45_duplicate_article_in_a_payload_is_rejected(catalog):
    """Never guessed at: an ambiguous diff could re-shelf the wrong line."""
    with pytest.raises(WmsError) as caught:
        services.apply_order_payload(
            onec_order(lines=[line(*OIL, 2), line(*OIL, 3)])
        )
    assert caught.value.code == "DUPLICATE_ARTICLE"
    assert Order.objects.count() == 0


def test_br60_lines_join_to_the_catalog_by_article_not_name(catalog):
    """The same article under a changed name still matches its position."""
    services.apply_order_payload(onec_order(lines=[line(*OIL, 4)]))
    services.apply_order_payload(
        onec_order(lines=[line(OIL[0], "MOBIL — RENAMED IN 1C", 4)])
    )

    assert Position.objects.count() == 1
    assert Position.objects.get().line_name == "MOBIL — RENAMED IN 1C"


def test_br68_the_key_is_year_and_document_number(catalog):
    """The number resets yearly, so the same number in two years is two orders."""
    services.apply_order_payload(onec_order(doc_year=2025, lines=[line(*OIL, 1)]))
    services.apply_order_payload(onec_order(doc_year=2026, lines=[line(*OIL, 1)]))
    assert Order.objects.count() == 2


def test_br50_business_date_is_the_tbilisi_calendar_day():
    """02:00 in Tbilisi is the previous UTC day, and must not group backwards."""
    tbilisi_2am = datetime(2026, 8, 18, 2, 0, tzinfo=ZoneInfo("Asia/Tbilisi"))
    assert tbilisi_2am.astimezone(UTC).date() == date(2026, 8, 17)
    assert business_date(tbilisi_2am) == date(2026, 8, 18)


def test_br10_distributor_orders_group_by_customer_and_day(catalog):
    first = services.apply_order_payload(
        onec_order(doc_number="10002", lines=[line(*OIL, 1)])
    )
    second = services.apply_order_payload(
        onec_order(doc_number="81344", lines=[line(*PART, 1)])
    )
    assert first.group_key == second.group_key
    assert set(services.group_order_numbers(first)) == {"10002", "81344"}


def test_br09_shop_orders_never_group(catalog):
    order = services.apply_order_payload(
        onec_order(doc_number="90002", lines=[line(*OIL, 1)], driver_name=None,
                   sales_agent="მაღაზია1")
    )
    assert order.group_key is None
    assert services.group_order_numbers(order) == ["90002"]


def test_br11_grouping_is_display_only_each_order_keeps_its_own_row(catalog):
    services.apply_order_payload(onec_order(doc_number="10002", lines=[line(*OIL, 1)]))
    services.apply_order_payload(onec_order(doc_number="81344", lines=[line(*PART, 1)]))
    # Two orders, two completion signals, two reporting records.
    assert Order.objects.count() == 2


def test_br42_prices_are_snapshot_onto_the_line_at_intake(catalog):
    services.apply_order_payload(
        onec_order(lines=[line(*OIL, 2, price="150.0000", discount="60.00", net="240.00")])
    )
    position = Position.objects.get()
    assert position.unit_price_gross == Decimal("150.0000")
    assert position.discount == Decimal("60.0000")
    assert position.amount_net == Decimal("240.0000")


def test_br36_an_unmapped_article_defaults_to_parts_and_is_unreviewed(db):
    services.apply_order_payload(
        onec_order(lines=[line("BRAND-NEW", "TOTAL - ახალი პროდუქტი", 1)])
    )
    # BR-90, BR-91: the product 1C has never sent before is created under the
    # brand its name states, not under the bare part number.
    article = Article.objects.get(pk="TOTAL~BRAND-NEW")
    assert article.department == Department.PARTS
    assert article.department_reviewed is False


def test_intake_never_overwrites_a_reviewed_department(catalog):
    """1C owns the name and price; the department is the WMS's own record (BR-46)."""
    services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    catalog["oil"].refresh_from_db()
    assert catalog["oil"].department == Department.OILS
    assert catalog["oil"].department_reviewed is True


# --------------------------------------------------------------------------
# Flow 6 — 1C changes an order
# --------------------------------------------------------------------------


def test_br81_an_update_carries_the_full_order_not_a_delta(catalog):
    services.apply_order_payload(onec_order(lines=[line(*OIL, 2), line(*PART, 1)]))
    # The part is simply absent from the second payload, which means removed.
    services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    assert Position.objects.count() == 1


def test_flow6_added_line_appears_in_the_matching_queue(catalog):
    services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    services.apply_order_payload(onec_order(lines=[line(*OIL, 2), line(*PART, 3)]))

    part_position = Position.objects.get(article=PART_KEY)
    assert part_position.department == Department.PARTS
    assert part_position.status == PositionStatus.VACANT


def test_flow6_line_added_to_a_completed_order_reopens_it(catalog, oils_picker):
    """5/5 becomes 5/9. Completion reverses, which doc 01 calls required behaviour."""
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    order.refresh_from_db()
    assert order.status == "completed"

    services.apply_order_payload(onec_order(lines=[line(*OIL, 1), line(*PART, 2)]))

    order.refresh_from_db()
    assert order.status == "active"
    assert order.completed_at is None


def test_br05_a_second_completion_is_signalled_to_1c_like_the_first(
    catalog, oils_picker, parts_picker
):
    """Completion reverses, so an order really can be collected twice — and the
    second time is a separate thing 1C has to be told.

    Keyed on the order id alone, the second event collided with the first and
    the outbox dropped it (BR-64). The truck left, and the operator in 1C had no
    signal to post the realization against. BR-83's reservation released once
    and never again.
    """
    from apps.accounts.services import clock_in
    from apps.integration.models import OutboxEvent
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    collected = OutboxEvent.objects.filter(event_type="order_completed")
    assert collected.count() == 1

    # 1C appends to the finished order, and the picker finishes it again.
    services.apply_order_payload(onec_order(lines=[line(*OIL, 1), line(*PART, 1)]))
    order.refresh_from_db()
    assert order.status == "active"

    # BR-12 routes the parts line to the parts team, and BR-48 makes the order
    # wait for it.
    clock_in(parts_picker)
    part = order.positions.get(article_id=PART_KEY)
    claim_position(parts_picker, part.pk)
    record_scan(parts_picker, part.pk, "5901234123457", new_uuid())

    order.refresh_from_db()
    assert order.status == "completed"
    assert collected.count() == 2, "the second collection reaches 1C too"

    # Numbered in sequence, the same shape BR-87 gives a re-forwarded
    # discrepancy — so 1C can tell the two apart and act on the later one.
    keys = sorted(collected.values_list("idempotency_key", flat=True))
    assert keys == [f"order-completed-{order.id}-1", f"order-completed-{order.id}-2"]

    # Each event restates the whole order rather than a delta, so the second
    # one is what an operator acts on.
    latest = collected.get(idempotency_key=f"order-completed-{order.id}-2")
    assert len(latest.payload["lines"]) == 2


def test_br05_completing_the_same_order_once_still_sends_exactly_one_event(catalog, oils_picker):
    """The numbering must not turn one collection into two signals."""
    from apps.accounts.services import clock_in
    from apps.integration.models import OutboxEvent
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    # An unchanged payload re-applied (BR-65 resync) settles completion again.
    services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))

    assert OutboxEvent.objects.filter(event_type="order_completed").count() == 1
    order.refresh_from_db()
    assert order.completion_count == 1


def test_flow6_reduced_line_with_nothing_picked_creates_no_return_task(catalog):
    services.apply_order_payload(onec_order(lines=[line(*OIL, 10)]))
    services.apply_order_payload(onec_order(lines=[line(*OIL, 4)]))

    assert Position.objects.get().qty_required == 4
    assert ReturnToShelfTask.objects.count() == 0


def test_flow6_reduced_line_with_work_picked_creates_a_return_task(catalog, oils_picker):
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 5)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    for _ in range(5):
        record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))

    task = ReturnToShelfTask.objects.get()
    assert task.qty == 3  # the picker puts three back
    position.refresh_from_db()
    assert position.qty_picked == 2
    assert position.qty_required == 2


def test_flow6_removed_line_with_work_picked_creates_a_return_task(catalog, oils_picker):
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2), line(*PART, 1)]))
    position = order.positions.get(article=OIL_KEY)
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.apply_order_payload(onec_order(lines=[line(*PART, 1)]))

    task = ReturnToShelfTask.objects.get()
    assert task.qty == 2
    position.refresh_from_db()
    assert position.status == PositionStatus.RETURN_TO_SHELF


def test_flow6_a_removed_line_that_comes_back_is_pickable_again(catalog, oils_picker):
    """Flow 6: 1C removing a line and asking for it again is work reappearing.

    The position survives removal because a return-to-shelf task points at it,
    and it comes to rest in `returned`. Nothing used to move it out of there, so
    the line was unclaimable *and* not outstanding at the same time — the order
    closed as collected and the customer was short.
    """
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, complete_return_task, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2), line(*PART, 1)]))
    position = order.positions.get(article=OIL_KEY)
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    # 1C drops the line; a picker shelves the one unit that was collected.
    services.apply_order_payload(onec_order(lines=[line(*PART, 1)]))
    complete_return_task(oils_picker, ReturnToShelfTask.objects.get().pk)
    position.refresh_from_db()
    assert position.status == PositionStatus.RETURNED

    # 1C asks for it again, at the same quantity — so neither the raised branch
    # nor the reduced branch fires, which is what used to leave it stuck.
    order = services.apply_order_payload(onec_order(lines=[line(*PART, 1), line(*OIL, 2)]))

    position.refresh_from_db()
    assert position.status == PositionStatus.VACANT
    assert position.qty_picked == 0  # the collected unit went back on the shelf
    assert position.qty_required == 2
    assert services.outstanding_count(order) == 2  # the order cannot complete


def test_flow6_a_line_that_comes_back_at_a_new_size_reopens_at_that_size(catalog, oils_picker):
    """Reopening happens before the quantity is compared, so both apply."""
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, complete_return_task, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2), line(*PART, 1)]))
    position = order.positions.get(article=OIL_KEY)
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.apply_order_payload(onec_order(lines=[line(*PART, 1)]))
    complete_return_task(oils_picker, ReturnToShelfTask.objects.get().pk)

    services.apply_order_payload(onec_order(lines=[line(*PART, 1), line(*OIL, 5)]))

    position.refresh_from_db()
    assert position.status == PositionStatus.VACANT
    assert position.qty_required == 5
    assert position.qty_picked == 0


def test_flow6_a_line_reopens_while_its_units_are_still_going_back(catalog, oils_picker):
    """The return task is left to be closed on its own (BR-19, BR-49).

    Those units are on a trolley and still have to reach a shelf. Reopening the
    position must not cancel that, and closing the task afterwards must not drag
    the position back to `returned`.
    """
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, complete_return_task, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2), line(*PART, 1)]))
    position = order.positions.get(article=OIL_KEY)
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.apply_order_payload(onec_order(lines=[line(*PART, 1)]))
    position.refresh_from_db()
    assert position.status == PositionStatus.RETURN_TO_SHELF

    # Back on the order before anybody has shelved anything.
    services.apply_order_payload(onec_order(lines=[line(*PART, 1), line(*OIL, 2)]))
    position.refresh_from_db()
    assert position.status == PositionStatus.VACANT

    task = ReturnToShelfTask.objects.get()
    assert task.status == "pending"  # the units still owe the shelf a trip

    complete_return_task(oils_picker, task.pk)
    position.refresh_from_db()
    assert position.status == PositionStatus.VACANT  # not dragged back


def test_br63_a_deleted_order_1c_sends_again_is_pickable_again(catalog):
    """The same gap, reached the other way.

    `delete_order` puts every unpicked position into `returned`, and an update
    on a deleted order revives it (BR-63 is explicit in both directions). Every
    line arrived stuck, so the revived order completed on the spot.
    """
    services.apply_order_payload(onec_order(lines=[line(*OIL, 2), line(*PART, 1)]))
    services.delete_order(2026, "10002")

    order = Order.objects.get()
    assert order.is_deleted is True
    assert {p.status for p in order.positions.all()} == {PositionStatus.RETURNED}

    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2), line(*PART, 1)]))

    order.refresh_from_db()
    assert order.is_deleted is False
    assert {p.status for p in order.positions.all()} == {PositionStatus.VACANT}
    assert services.outstanding_count(order) == 2
    assert order.status == "active"


def test_flow6_order_emptied_entirely_disappears(catalog):
    services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    services.apply_order_payload(onec_order(lines=[]))

    order = Order.objects.get()
    assert order.is_deleted is True


def test_flow6_an_order_emptied_mid_pick_is_deleted_not_completed(catalog, oils_picker):
    """Flow 6 asks whether **1C sent any lines**, not whether any position survived.

    `_remove_line` keeps a position that had units picked against it, because a
    return-to-shelf task points at it. Asking `positions.exists()` therefore
    still found rows for an order 1C had just emptied — so the soft delete was
    skipped, `_refresh_completion` found nothing outstanding (every survivor is
    in a return state, and none of those are owed work), and the order was
    marked collected.

    That queued an `order.completed` event, carrying an empty line list, for an
    operator to read as a delivery that went out of the door.
    """
    from apps.accounts.services import clock_in
    from apps.integration.models import OutboxEvent
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    OutboxEvent.objects.all().delete()

    services.apply_order_payload(onec_order(lines=[]))

    order.refresh_from_db()
    assert order.is_deleted is True
    assert order.status != "completed"
    assert order.completed_at is None
    # Nothing is told to 1C. They cancelled it; they do not need it back as a
    # collection, and least of all one with no lines on it.
    assert list(OutboxEvent.objects.values_list("event_type", flat=True)) == []


def test_flow6_an_emptied_order_still_owes_its_units_to_the_shelf(catalog, oils_picker):
    """Deletion is soft precisely so this survives it (BR-19, BR-49).

    The goods are on a trolley. The order going away must not take the
    instruction to reshelve them with it.
    """
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, complete_return_task, open_return_tasks
    from apps.picking.services import record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.apply_order_payload(onec_order(lines=[]))

    task = ReturnToShelfTask.objects.get()
    assert task.qty == 1
    assert task.status == "pending"
    # Still open to any picker, and still closeable, on a deleted order.
    assert list(open_return_tasks()) == [task]
    complete_return_task(oils_picker, task.pk)
    task.refresh_from_db()
    assert task.status == "done"


def test_flow6_an_order_emptied_mid_pick_is_deleted_not_completed(catalog, oils_picker):
    """Flow 6: emptied means gone, whether or not anybody had started on it.

    The test used to be "did any position survive the diff", and a position with
    units picked against it deliberately survives — a return-to-shelf task
    points at it. So a cancelled order fell through to `_refresh_completion`,
    where none of the return states counts as outstanding, and was marked
    collected. **That put an `order.completed` event on the outbox, carrying no
    lines at all, for a 1C operator to read as a delivery that went out.**
    """
    from apps.accounts.services import clock_in
    from apps.integration.models import OutboxEvent
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    OutboxEvent.objects.all().delete()

    services.apply_order_payload(onec_order(lines=[]))

    order.refresh_from_db()
    assert order.is_deleted is True
    assert not OutboxEvent.objects.filter(event_type="order_completed").exists()
    # The unit that was collected still owes the shelf a trip (BR-19).
    assert ReturnToShelfTask.objects.get().qty == 1


def test_flow6_an_already_completed_order_that_1c_empties_is_deleted(catalog, oils_picker):
    """The same, from the other end: fully picked, then cancelled."""
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    order.refresh_from_db()
    assert order.status == "completed"

    services.apply_order_payload(onec_order(lines=[]))

    order.refresh_from_db()
    assert order.is_deleted is True
    assert ReturnToShelfTask.objects.get().qty == 2


def test_emptying_an_order_twice_owes_the_shelf_one_trip(catalog, oils_picker):
    """`apply_order_payload` claims to be idempotent, and for removals it was not.

    Removing an already-removed line raised a second return-to-shelf task for
    units that already owed one, so a picker was told to put the same bottle
    back twice. `ResyncView` calls this with no inbox key in front of it, and
    BR-65 reconciliation exists to be run again — so this needs no replayed
    webhook to reach.
    """
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.apply_order_payload(onec_order(lines=[]))
    services.apply_order_payload(onec_order(lines=[]))
    services.apply_order_payload(onec_order(lines=[]))

    assert ReturnToShelfTask.objects.count() == 1


def test_emptying_an_order_after_the_units_are_shelved_keeps_the_trail(catalog, oils_picker):
    """Once the task is closed `qty_picked` is zero again, and the old rule read
    that as a line with nothing picked — deleting the position and orphaning
    every task that pointed at it."""
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, complete_return_task, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.apply_order_payload(onec_order(lines=[]))
    complete_return_task(oils_picker, ReturnToShelfTask.objects.get().pk)

    services.apply_order_payload(onec_order(lines=[]))

    assert order.positions.count() == 1
    assert ReturnToShelfTask.objects.filter(position__isnull=True).count() == 0


def test_br63_deletion_arrives_as_an_explicit_event(catalog, oils_picker):
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.delete_order(order.doc_year, order.doc_number)

    order.refresh_from_db()
    assert order.is_deleted is True
    assert order.deleted_at is not None
    # Everything already picked owes a return to the shelf.
    assert ReturnToShelfTask.objects.get().qty == 1
    # And the picker's BR-02 lock is released, because the work no longer exists.
    assert oils_picker.held_position is None


def test_br28_the_wms_never_creates_orders():
    """There is no create-order service and no endpoint for one."""
    assert not hasattr(services, "create_order")


# --------------------------------------------------------------------------
# The picker's list
# --------------------------------------------------------------------------


def test_br71_urgent_first_then_oldest_first(catalog, oils_picker):
    first = services.apply_order_payload(onec_order(doc_number="1", lines=[line(*OIL, 1)]))
    second = services.apply_order_payload(onec_order(doc_number="2", lines=[line(*OIL, 1)]))
    third = services.apply_order_payload(onec_order(doc_number="3", lines=[line(*OIL, 1)]))

    services.set_priority(third, Priority.URGENT, actor=oils_picker)
    services.set_priority(second, Priority.HIGH, actor=oils_picker)

    numbers = [
        o.doc_number for o in services.orders_for_picker(oils_picker, view="team")
    ]
    assert numbers == [third.doc_number, second.doc_number, first.doc_number]


def test_br77_an_order_emptied_for_one_team_leaves_that_teams_list(
    catalog, oils_picker, parts_picker
):
    from apps.accounts.services import clock_in

    clock_in(oils_picker)
    clock_in(parts_picker)
    services.apply_order_payload(onec_order(lines=[line(*OIL, 1), line(*PART, 1)]))

    assert services.orders_for_picker(oils_picker).count() == 1
    assert services.orders_for_picker(parts_picker).count() == 1

    # 1C drops the oils line.
    services.apply_order_payload(onec_order(lines=[line(*PART, 1)]))

    assert services.orders_for_picker(oils_picker).count() == 0
    assert services.orders_for_picker(parts_picker).count() == 1


def test_br55_the_all_items_view_shows_other_teams_work(catalog, parts_picker):
    services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))

    assert services.orders_for_picker(parts_picker, view="team").count() == 0
    assert services.orders_for_picker(parts_picker, view="all").count() == 1


def test_br08_priority_comes_from_the_manager_not_1c(catalog, manager):
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    assert order.priority == Priority.NORMAL  # nothing in the payload can set it

    services.set_priority(order, Priority.URGENT, actor=manager)
    order.refresh_from_db()
    assert order.priority == Priority.URGENT


def test_br74_an_order_can_be_reassigned_and_unassigned(catalog, manager, oils_picker):
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))

    services.assign_order(order, oils_picker, actor=manager)
    order.refresh_from_db()
    assert order.assigned_to_id == oils_picker.pk

    services.assign_order(order, None, actor=manager)
    order.refresh_from_db()
    assert order.assigned_to_id is None
    assert order.assigned_at is None


def test_br13_an_order_cannot_be_assigned_to_somebody_who_cannot_pick_it(
    catalog, manager, parts_picker
):
    """Found in the user's own test data, 24 August 2026: an oils-only order
    assigned to a parts picker. BR-12 means they could not pick a line of it,
    so the assignment reserved nothing while every screen showed the order as
    theirs — the manager believing it allocated and the assignee never seeing
    it."""
    from apps.common.errors import WmsError

    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))

    with pytest.raises(WmsError) as caught:
        services.assign_order(order, parts_picker, actor=manager)

    assert caught.value.code == "ASSIGNEE_CANNOT_PICK_IT"
    order.refresh_from_db()
    assert order.assigned_to_id is None


def test_br13_an_order_cannot_be_assigned_to_a_manager(catalog, manager, oils_picker):
    """The same defect through a different door, and the one the guard missed.

    A manager has no team (BR-14), and the check returned early on exactly that
    — so the assignment was accepted and the order stopped existing for the
    floor: off every picker's list, and the claim's conditional UPDATE matching
    no rows for anybody.
    """
    from apps.common.errors import WmsError

    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))

    with pytest.raises(WmsError) as caught:
        services.assign_order(order, manager, actor=manager)

    assert caught.value.code == "ASSIGNEE_CANNOT_PICK_IT"
    order.refresh_from_db()
    assert order.assigned_to_id is None
    # And the order is still ordinary work for the team it routes to.
    assert services.orders_for_picker(oils_picker).filter(pk=order.pk).exists()


def test_br13_an_order_cannot_be_assigned_to_a_closed_account(
    catalog, manager, oils_picker
):
    """BR-86 closes accounts rather than deleting them, so a deactivated picker
    is still a pickable-looking name in the list. Assigning to one freezes the
    order behind an account nobody can sign into."""
    from apps.common.errors import WmsError

    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    oils_picker.is_active = False
    oils_picker.save(update_fields=["is_active"])

    with pytest.raises(WmsError) as caught:
        services.assign_order(order, oils_picker, actor=manager)

    assert caught.value.code == "ASSIGNEE_CANNOT_PICK_IT"
    order.refresh_from_db()
    assert order.assigned_to_id is None


def test_br13_a_mixed_order_can_go_to_either_team(catalog, manager, oils_picker):
    """The refusal above must not catch the ordinary case: an oils picker takes
    the oils half of a mixed order and the parts half stays with parts."""
    order = services.apply_order_payload(
        onec_order(lines=[line(*OIL, 1), line(*PART, 1)])
    )

    services.assign_order(order, oils_picker, actor=manager)

    order.refresh_from_db()
    assert order.assigned_to_id == oils_picker.pk


def test_br13_an_assigned_order_leaves_the_other_pickers_list(
    catalog, manager, oils_picker, second_oils_picker
):
    """Raised by the user, 24 August 2026.

    Assignment already refused the *claim*; what it did not do was stop the
    order being listed. A colleague saw the card, saw its position badged
    "free", and had no way to tell that it was already somebody's job.
    """
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    assert services.orders_for_picker(second_oils_picker).count() == 1

    services.assign_order(order, oils_picker, actor=manager)

    assert services.orders_for_picker(second_oils_picker).count() == 0
    assert services.orders_for_picker(oils_picker).count() == 1


def test_br13_an_assigned_order_comes_back_when_it_is_released(
    catalog, manager, oils_picker, second_oils_picker
):
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    services.assign_order(order, oils_picker, actor=manager)
    assert services.orders_for_picker(second_oils_picker).count() == 0

    services.assign_order(order, None, actor=manager)

    assert services.orders_for_picker(second_oils_picker).count() == 1


def test_br13_the_other_team_keeps_its_share_of_an_assigned_order(
    catalog, manager, oils_picker, parts_picker
):
    """The half of this rule that keeps a warehouse moving: an oils picker's
    assignment cannot swallow the parts items, or nobody could ever pick them
    and BR-48 would leave the order permanently unfinished."""
    order = services.apply_order_payload(
        onec_order(lines=[line(*OIL, 1), line(*PART, 1)])
    )

    services.assign_order(order, oils_picker, actor=manager)

    card = services.orders_for_picker(parts_picker).first()
    assert card is not None
    assert card.my_total == 1  # their own item, and only it
    assert services.orders_for_picker(oils_picker).first().my_total == 1


def test_br55_an_assigned_order_is_still_visible_in_the_all_items_view(
    catalog, manager, oils_picker, second_oils_picker
):
    """Chosen with the user: hidden from the list somebody works from, still
    findable in the read-only view, where nothing is claimable anyway."""
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 1)]))
    services.assign_order(order, oils_picker, actor=manager)

    assert services.orders_for_picker(second_oils_picker, view="team").count() == 0
    assert services.orders_for_picker(second_oils_picker, view="all").count() == 1


# --------------------------------------------------------------------------
# Reservations
# --------------------------------------------------------------------------


def test_br20_an_arriving_order_raises_the_reserved_quantity(catalog):
    services.apply_order_payload(onec_order(lines=[line(*OIL, 12)]))
    assert services.reserved_stock([OIL_KEY]) == {OIL_KEY: 12}


def test_br83_a_reservation_releases_on_completion(catalog, oils_picker):
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 2)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    # Half picked: the outstanding half is still reserved.
    assert services.reserved_stock([OIL_KEY]) == {OIL_KEY: 1}

    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    assert services.reserved_stock([OIL_KEY]) == {}


def test_br20_a_line_1c_removed_stops_reserving_stock(catalog, oils_picker):
    """The units are going back on the shelf, so nothing is owed against them.

    `_remove_line` keeps a position that had units picked — a return task points
    at it — and leaves `qty_required` at the old value. `RETURN_TO_SHELF` was
    missing from the exclusion, so a line 1C had *deleted* went on reserving the
    difference until somebody closed the task, and for ever if nobody did.
    Available stock (BR-22) read low for goods nothing was waiting for.
    """
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    clock_in(oils_picker)
    order = services.apply_order_payload(
        onec_order(lines=[line(*OIL, 10), line(*PART, 2)])
    )
    position = order.positions.get(article_id=OIL_KEY)
    claim_position(oils_picker, position.pk)
    for _ in range(4):
        record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    assert services.reserved_stock([OIL_KEY]) == {OIL_KEY: 6}

    # 1C drops the oils line entirely.
    services.apply_order_payload(onec_order(lines=[line(*PART, 2)]))

    position.refresh_from_db()
    assert position.status == PositionStatus.RETURN_TO_SHELF
    assert services.reserved_stock([OIL_KEY]) == {}


def test_br20_a_blocked_line_is_still_reserved(catalog, oils_picker):
    """The counterpart, so the exclusion above does not go too far: a not-found
    line is still on the order and still owed, whatever the shelf held."""
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, report_not_found

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(*OIL, 10)]))
    position = order.positions.get()
    claim_position(oils_picker, position.pk)
    report_not_found(oils_picker, position.pk)

    assert services.reserved_stock([OIL_KEY]) == {OIL_KEY: 10}


def test_br61_a_renumbered_product_is_not_reported_as_a_catalog_gap(catalog, manager):
    """The gap alert has to ask the question the claim gate asks.

    It read `Article.has_barcodes`, about one article number; the claim gate
    reads `has_scannable_barcode`, which follows the BR-89 link because a
    renumbered product's codes moved to the number that replaced it. So every
    renumbered product was announced to both managers as
    `შტრიხკოდი აკლია` — for a product that scans perfectly well.
    """
    from apps.catalog import services as catalog_services
    from apps.catalog.models import Article
    from apps.notifications.models import Notification, NotificationType

    renumbered = Article.objects.create(
        article="151999", brand="MOBIL", name="MOBIL - 05W40 - new number"
    )
    catalog_services.link_renumbered(renumbered.pk, OIL_KEY, actor=manager)
    assert catalog_services.has_scannable_barcode(renumbered.pk) is True

    from apps.integration.services import fetch_missing_barcodes

    class NoBarcodes1C:
        def get_barcodes(self, keys):
            return []

    services.apply_order_payload(
        onec_order(lines=[line("151999", "MOBIL - 05W40 - new number", 1)])
    )
    # 1C has nothing under the new number either; the link is what answers.
    fetch_missing_barcodes(client=NoBarcodes1C())

    assert not Notification.objects.filter(type=NotificationType.CATALOG_GAP).exists()


def test_br61_a_product_with_no_barcode_anywhere_is_still_reported(catalog, manager):
    """The counterpart: the alert must keep firing for a real gap — once 1C has
    answered that it holds no barcode for the product."""
    from apps.integration.services import fetch_missing_barcodes
    from apps.notifications.models import Notification, NotificationType

    class NoBarcodes1C:
        def get_barcodes(self, keys):
            return []

    services.apply_order_payload(
        onec_order(lines=[line("NOBAR-1", "BOSCH - უცნობი", 1)])
    )
    fetch_missing_barcodes(client=NoBarcodes1C())

    assert Notification.objects.filter(type=NotificationType.CATALOG_GAP).exists()


def test_br82_there_is_no_stock_table():
    """`reserved_stock` is computed from positions; totals come live from 1C."""
    from django.apps import apps

    names = {model.__name__ for model in apps.get_models()}
    assert "Stock" not in names
    assert "StockLevel" not in names


# --------------------------------------------------------------------------
# Rules that were implemented but carried no test named for them.
# Doc 02 §13: "A rule with no test is not implemented."
# --------------------------------------------------------------------------


def test_br44_1c_supplies_gross_price_discount_and_net_as_three_fields(catalog):
    """BR-44: three separate fields, stored as three separate columns.

    Deriving any one of them from the other two would round, and BR-42 needs the
    snapshot to reproduce an issued report exactly.
    """
    payload = onec_order(
        lines=[line(OIL[0], OIL[1], 12, price="150.0000", discount="60.00", net="1740.00")]
    )
    order = services.apply_order_payload(payload)

    position = Position.objects.get(order=order, article_id=OIL_KEY)
    assert position.unit_price_gross == Decimal("150.0000")
    assert position.discount == Decimal("60.0000")
    assert position.amount_net == Decimal("1740.0000")
    # 12 x 150 = 1800, less 60 discount = 1740. Stored, never recomputed.
    assert position.qty_required * position.unit_price_gross - position.discount == (
        position.amount_net
    )


def test_br47_a_picker_sees_their_team_share_and_a_count_of_the_rest(
    catalog, oils_picker, parts_picker
):
    """BR-47: the default view is this team's positions, plus a hint that the
    order is not finished just because this team's share is."""
    services.apply_order_payload(
        onec_order(lines=[line(OIL[0], OIL[1], 4), line(PART[0], PART[1], 3)])
    )

    for_oils = services.orders_for_picker(oils_picker).first()
    for_parts = services.orders_for_picker(parts_picker).first()

    assert for_oils.my_total == 1 and for_oils.other_dept == 1
    assert for_parts.my_total == 1 and for_parts.other_dept == 1


def test_br24_1c_is_the_source_of_truth_for_stock(catalog, oils_picker):
    """BR-24: the WMS never holds a stock figure of its own.

    `test_br82_there_is_no_stock_table` asserts the absence of the table; this
    asserts the consequence — every total on the stock library comes from the
    adapter at query time, so a 1C that reports differently wins immediately and
    nothing needs reconciling.
    """
    from apps.integration.client import get_onec_client

    services.apply_order_payload(onec_order(lines=[line(OIL[0], OIL[1], 4)]))

    first = get_onec_client().get_stock([OIL_KEY])
    reserved = services.reserved_stock([OIL_KEY])

    # The reserved figure is ours and derived from positions; the total is not.
    assert reserved[OIL_KEY] == 4
    assert OIL_KEY in first
    assert not any(
        f.name in {"stock", "total_stock", "quantity_on_hand"}
        for f in Article._meta.get_fields()
    ), "BR-24: no stock column may live on Article"


# --------------------------------------------------------------------------
# Diff cases that only happen when 1C changes its mind late
# --------------------------------------------------------------------------


def test_a_completed_line_that_grows_becomes_outstanding_work_again(catalog, oils_picker):
    """The customer adds to an order a picker has already finished.

    Without reopening it the extra units are never collected and the order
    ships short — with nothing on any screen to say so, because the position
    still reads as done.
    """
    from apps.accounts.services import clock_in
    from apps.picking import services as picking

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(OIL[0], OIL[1], 4)]))
    position = Position.objects.get(order=order)

    picking.claim_position(oils_picker, position.pk)
    picking.record_scan(oils_picker, position.pk, "4620000000012", new_uuid())  # 1-pack
    for _ in range(3):
        picking.record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    position.refresh_from_db()
    assert position.status == PositionStatus.COMPLETED
    order.refresh_from_db()
    assert order.status == "completed"

    services.apply_order_payload(onec_order(lines=[line(OIL[0], OIL[1], 6)]))

    position.refresh_from_db()
    assert position.qty_required == 6
    assert position.status == PositionStatus.VACANT, "the line is claimable again"
    assert position.completed_at is None
    assert position.qty_picked == 4, "what was already collected still counts"

    order.refresh_from_db()
    assert order.status == "active", "the order reopens with it"


def test_a_reduction_down_to_what_is_already_collected_completes_the_line(
    catalog, oils_picker
):
    """1C trims an order to exactly what the picker has in hand.

    There is nothing left to collect, so the line is finished — and the picker's
    lock has to be released, or they would be stuck holding a position with no
    work left in it and unable to clock out (BR-04).
    """
    from apps.accounts.services import clock_in
    from apps.picking import services as picking

    clock_in(oils_picker)
    order = services.apply_order_payload(onec_order(lines=[line(OIL[0], OIL[1], 10)]))
    position = Position.objects.get(order=order)

    picking.claim_position(oils_picker, position.pk)
    for _ in range(3):
        picking.record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    position.refresh_from_db()
    assert position.qty_picked == 3
    assert position.holder_id == oils_picker.pk

    services.apply_order_payload(onec_order(lines=[line(OIL[0], OIL[1], 3)]))

    position.refresh_from_db()
    assert position.status == PositionStatus.COMPLETED
    assert position.qty_required == 3
    assert position.holder is None, "BR-02: the lock is released with the work"
    oils_picker.refresh_from_db()
    assert oils_picker.held_position is None, "the picker can now clock out"


def test_the_all_items_card_counts_the_whole_order_not_one_teams_share(
    catalog, oils_picker
):
    """BR-48's counter is the team's share, and that is right in the default
    view. In the all-items view it is not: the picker has asked to see the whole
    warehouse's work, and a card reading "0 / 1" is describing a slice they did
    not ask about.

    Raised by the user against an order holding one oils position and two parts
    ones, which read "0 / 1" in both views.
    """
    services.apply_order_payload(
        onec_order(
            doc_number="81900",
            lines=[line(*OIL, 4), line(*PART, 3), line("FOF-10123", "AMC - ფილტრი ჰაერის", 2)],
        )
    )

    card = services.orders_for_picker(oils_picker, view="all").first()

    assert card.my_total == 1  # BR-47, still the team's share
    assert card.other_dept == 2
    assert card.all_total == 3
    assert card.all_done == 0


# --------------------------------------------------------------------------
# The past list is a day, not a history — BR-50
# --------------------------------------------------------------------------


def _complete(order):
    """Mark every position collected, the way a finished pick leaves it."""
    order.positions.update(status=PositionStatus.COMPLETED, qty_picked=1, qty_required=1)
    services.refresh_completion(order)
    order.refresh_from_db()
    return order


def test_the_past_list_is_one_warehouse_day_not_everything_ever(catalog, oils_picker):
    """It was every order the warehouse had ever completed, with no window.

    The screen keeps both scopes loaded to put a count on each tab and polled
    both every three seconds, so each phone re-fetched the whole completed
    history twenty times a minute — growing for the life of the installation,
    and invisible in any test that runs against a fresh database.
    """
    from datetime import timedelta

    today = _complete(
        services.apply_order_payload(onec_order(doc_number="TODAY", lines=[line(*OIL, 1)]))
    )
    older = _complete(
        services.apply_order_payload(onec_order(doc_number="OLD", lines=[line(*OIL, 1)]))
    )
    Order.objects.filter(pk=older.pk).update(completed_at=today.completed_at - timedelta(days=3))

    numbers = [o.doc_number for o in services.orders_for_picker(oils_picker, scope="past")]

    assert numbers == ["TODAY"]


def test_a_search_still_reaches_back_past_the_window(catalog, oils_picker):
    """Bounding the list must not break the one thing the tab is used for."""
    from datetime import timedelta

    _complete(services.apply_order_payload(onec_order(doc_number="TODAY", lines=[line(*OIL, 1)])))
    older = _complete(
        services.apply_order_payload(onec_order(doc_number="OLD", lines=[line(*OIL, 1)]))
    )
    Order.objects.filter(pk=older.pk).update(
        completed_at=older.completed_at - timedelta(days=90)
    )

    found = [
        o.doc_number
        for o in services.orders_for_picker(oils_picker, scope="past", query="OLD")
    ]

    assert found == ["OLD"]


def test_the_active_list_is_not_windowed(catalog, oils_picker):
    """Only `past` grows without bound. Active work is bounded by the warehouse,
    and an old order still waiting is exactly what a picker must still see."""
    from datetime import timedelta

    order = services.apply_order_payload(onec_order(doc_number="STALE", lines=[line(*OIL, 1)]))
    Order.objects.filter(pk=order.pk).update(received_at=order.received_at - timedelta(days=30))

    numbers = [o.doc_number for o in services.orders_for_picker(oils_picker, scope="active")]

    assert numbers == ["STALE"]
