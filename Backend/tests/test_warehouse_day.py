"""A day in the warehouse, then a sweep for impossible states.

Every other test checks one rule in isolation. This runs the flows against each
other — several pickers, 1C changing its mind mid-pick, discrepancies, returns —
and then asserts a set of invariants over the *whole database*.

The invariants are the point. A rule can hold in every unit test and still be
violated by an interleaving nobody thought to write down, and the symptom of
that is a warehouse where the numbers stop adding up. Each one below is a state
that must never exist, whatever route the data took to get there.
"""

import uuid

import pytest
from django.db.models import Count, F, Q

from apps.accounts.models import Role, Team, User
from apps.accounts.services import clock_in, clock_out
from apps.catalog.models import Article, Barcode, Department
from apps.common.errors import WmsError
from apps.common.models import AuditLog
from apps.integration.models import OutboxEvent
from apps.orders.models import OrderStatus, Position, PositionStatus
from apps.orders.services import apply_order_payload
from apps.picking import services as picking
from apps.picking.models import Discrepancy, DiscrepancyStatus
from apps.returns import services as returns
from apps.returns.models import FlawedItem, FlawedSource
from tests.conftest import line, onec_order

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------
# The invariants
# --------------------------------------------------------------------------


def assert_no_impossible_states():
    """Everything that must never be true, regardless of how the day went."""
    failures = []

    def check(label, queryset):
        offenders = list(queryset[:5])
        if offenders:
            failures.append(f"{label}: {offenders}")

    # BR-40. The database has a CheckConstraint for this, so a hit here means
    # the constraint itself has gone missing from the schema.
    check(
        "positions collected beyond what the order requires",
        Position.objects.filter(qty_picked__gt=F("qty_required")).values_list("pk", flat=True),
    )

    # BR-02. A pending position with no holder is a lock nobody can release,
    # and it would sit in the queue looking claimable but refusing every claim.
    check(
        "pending positions with no holder",
        Position.objects.filter(status=PositionStatus.PENDING, holder__isnull=True)
        .values_list("pk", flat=True),
    )
    check(
        "holders on positions that are not pending",
        Position.objects.filter(holder__isnull=False)
        .exclude(status=PositionStatus.PENDING)
        .values_list("pk", flat=True),
    )

    # BR-02 again, from the other side: one pending position per picker.
    check(
        "pickers holding more than one position",
        User.objects.annotate(
            held=Count("held_positions", filter=Q(held_positions__status="pending"))
        ).filter(held__gt=1).values_list("username", flat=True),
    )

    # BR-03: completion means the required quantity was actually scanned.
    check(
        "completed positions whose count does not match the requirement",
        Position.objects.filter(status=PositionStatus.COMPLETED)
        .exclude(qty_picked=F("qty_required"))
        .values_list("pk", flat=True),
    )

    # BR-75: reporting a problem voids the scans and resets the count.
    check(
        "blocked positions still carrying a collected quantity",
        Position.objects.filter(
            status__in=[PositionStatus.BLOCKED_NOT_FOUND, PositionStatus.BLOCKED_SHORT],
            qty_picked__gt=0,
        ).values_list("pk", flat=True),
    )

    # BR-45: one article per order, or a diff becomes ambiguous.
    check(
        "orders with the same article twice",
        Position.objects.values("order_id", "article_id")
        .annotate(n=Count("pk")).filter(n__gt=1),
    )

    # BR-80: a barcode that resolved to two articles would make a scan a coin toss.
    check(
        "barcodes bound to more than one article",
        Barcode.objects.values("barcode").annotate(n=Count("article_id", distinct=True))
        .filter(n__gt=1),
    )

    # BR-17: auto-resolution is the only path to resolved, and it records why.
    check(
        "resolved discrepancies with no recorded source",
        Discrepancy.objects.filter(status=DiscrepancyStatus.RESOLVED)
        .filter(Q(resolved_by_source__isnull=True) | Q(resolved_by_source=""))
        .values_list("pk", flat=True),
    )

    # BR-64: the outbox key is what stops 1C applying an event twice.
    check(
        "outbox events sharing an idempotency key",
        OutboxEvent.objects.values("idempotency_key").annotate(n=Count("pk")).filter(n__gt=1),
    )

    # BR-29: a flawed record without its photo path is evidence that vanished
    # without the purge having run.
    check(
        "flawed items with neither a photo nor a purge timestamp",
        FlawedItem.objects.filter(photo="", photo_deleted_at__isnull=True)
        .values_list("pk", flat=True),
    )

    # BR-04: an open shift belongs to someone who can still work.
    check(
        "open shifts on deactivated accounts",
        User.objects.filter(is_active=False, shifts__clocked_out_at__isnull=True)
        .values_list("username", flat=True),
    )

    assert not failures, "impossible states found:\n  " + "\n  ".join(failures)


def assert_nothing_scanned_disappeared():
    """Conservation: every unit a picker scanned is still accounted for.

    `qty_picked` is deliberately *not* the sum of the scans. When 1C reduces an
    order below what has already been collected, the count is clamped to the new
    requirement and the surplus becomes a return-to-shelf task — the scan rows
    stay, because they are the true record of what left the shelf.

    So the law is not "the numbers match" but "nothing vanished": what was
    scanned is either counted toward the order or queued to go back.
    """
    from apps.picking.models import ReturnToShelfTask

    wrong = []
    for position in Position.objects.all():
        scanned = sum(
            scan.multiplier for scan in position.scans.filter(voided_at__isnull=True)
        )
        going_back = sum(
            task.qty for task in ReturnToShelfTask.objects.filter(position=position)
        )
        if scanned != position.qty_picked + going_back:
            wrong.append(
                f"position {position.pk}: scanned {scanned}, "
                f"but counted {position.qty_picked} + returning {going_back}"
            )

    assert not wrong, "units went missing: " + "; ".join(wrong)


# --------------------------------------------------------------------------
# The day
# --------------------------------------------------------------------------


@pytest.fixture
def warehouse(db):
    """Two teams, four pickers, a catalog with mixed pack sizes."""
    people = {}
    for username, team in [
        ("gio", Team.OILS), ("levan", Team.OILS),
        ("marco", Team.PARTS), ("dato", Team.PARTS),
    ]:
        user = User(username=username, first_name=username.title(), role=Role.PICKER, team=team)
        user.set_password("picker-pass-strong-1")
        user.save()
        people[username] = user

    boss = User(username="nino", first_name="Nino", role=Role.MANAGER)
    boss.set_password("manager-pass-strong-1")
    boss.save()
    people["nino"] = boss

    articles = {}
    for code, name, dept in [
        ("151776", "MOBIL - 05W40", Department.OILS),
        ("151780", "MOBIL - 10W40", Department.OILS),
        ("FOF-10091", "AMC - ფილტრი", Department.PARTS),
        ("BOTH-1", "TOTAL - უნივერსალური", Department.BOTH),
    ]:
        article = Article.objects.create(
            article=code, name=name, department=dept, department_reviewed=True
        )
        for index, multiplier in enumerate((1, 4, 12)):
            Barcode.objects.create(
                barcode=f"{code}-{index}", article=article, multiplier=multiplier
            )
        articles[code] = article

    return {"people": people, "articles": articles}


def scan_pack(picker, position, article_code, multiplier):
    return picking.record_scan(
        picker, position.pk, f"{article_code}-{ {1: 0, 4: 1, 12: 2}[multiplier] }",
        str(uuid.uuid4()),
    )


def test_a_full_day_leaves_no_impossible_state(warehouse):
    people = warehouse["people"]
    gio, levan, marco, nino = (people[n] for n in ("gio", "levan", "marco", "nino"))

    for picker in (gio, levan, marco):
        clock_in(picker)

    # --- morning: three orders arrive from 1C ---------------------------
    first = apply_order_payload(onec_order(
        doc_number="90001",
        lines=[line("151776", "MOBIL - 05W40", 12), line("FOF-10091", "AMC - ფილტრი", 4)],
    ))
    second = apply_order_payload(onec_order(
        doc_number="90002",
        lines=[line("151780", "MOBIL - 10W40", 8), line("BOTH-1", "უნივერსალური", 3)],
    ))

    # --- a clean pick ----------------------------------------------------
    oils_one = Position.objects.get(order=first, article_id="MOBIL~151776")
    picking.claim_position(gio, oils_one.pk)
    scan_pack(gio, oils_one, "151776", 12)
    oils_one.refresh_from_db()
    assert oils_one.status == PositionStatus.COMPLETED

    # --- a contested position: exactly one picker may hold it ------------
    parts_one = Position.objects.get(order=first, article_id="AMC~FOF-10091")
    picking.claim_position(marco, parts_one.pk)

    # Re-claiming what you already hold is a retry, not a conflict: a phone
    # whose response was lost must be able to ask again (doc 02 §9.1).
    picking.claim_position(marco, parts_one.pk)
    parts_one.refresh_from_db()
    assert parts_one.holder_id == marco.pk

    # A different picker is refused, and told who has it (BR-01).
    dato = people["dato"]
    clock_in(dato)
    with pytest.raises(WmsError) as raised:
        picking.claim_position(dato, parts_one.pk)
    assert raised.value.code == "POSITION_ALREADY_HELD"
    assert raised.value.details["holderName"] == marco.full_name

    # --- a picker reports a shortage on a partly-scanned position --------
    oils_two = Position.objects.get(order=second, article_id="MOBIL~151780")
    picking.claim_position(levan, oils_two.pk)
    scan_pack(levan, oils_two, "151780", 4)
    oils_two.refresh_from_db()
    assert oils_two.qty_picked == 4

    picking.report_insufficient(levan, oils_two.pk, qty_found=4)
    oils_two.refresh_from_db()
    assert oils_two.qty_picked == 0, "BR-75 voids the scans and resets the count"

    # --- the manager forwards it, then 1C corrects the order -------------
    issue = Discrepancy.objects.get(position=oils_two)
    picking.forward_discrepancy(issue.pk, comment="1C-ს გადაეგზავნა", actor=nino)

    apply_order_payload(onec_order(
        doc_number="90002",
        lines=[line("151780", "MOBIL - 10W40", 4), line("BOTH-1", "უნივერსალური", 3)],
    ))
    issue.refresh_from_db()
    assert issue.status == DiscrepancyStatus.RESOLVED
    assert issue.resolved_by_source == "1c_update"

    # --- 1C reduces an order below what was already collected ------------
    apply_order_payload(onec_order(
        doc_number="90001",
        lines=[line("151776", "MOBIL - 05W40", 5), line("FOF-10091", "AMC - ფილტრი", 4)],
    ))
    oils_one.refresh_from_db()
    assert oils_one.qty_required == 5
    assert oils_one.qty_picked == 5, "the surplus becomes a return-to-shelf task, not an overpick"

    # --- returns desk ----------------------------------------------------
    returns.record_good_return(gio, article_id="MOBIL~151776", qty=2)

    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (60, 60), (200, 30, 30)).save(buffer, format="JPEG")
    photo = SimpleUploadedFile("d.jpg", buffer.getvalue(), content_type="image/jpeg")
    flawed = returns.record_flawed(
        marco, article_id="AMC~FOF-10091", qty=1, reason="დაზიანებული",
        photo=photo, source=FlawedSource.SHELF_FOUND,
    )
    returns.write_off(flawed.pk, "ჩამოწერილია", actor=nino)

    # --- end of shift ----------------------------------------------------
    for picker in (gio, levan):
        held = picker.held_position
        if held:
            picking.release_position(picker, held.pk)
        clock_out(picker)

    # --- and now: is the database still coherent? ------------------------
    assert_no_impossible_states()
    assert_nothing_scanned_disappeared()


def test_the_day_left_a_complete_audit_trail(warehouse):
    """BR-31: every status change records who and when, in the same transaction
    as the change. A gap here means a change happened that nobody can account
    for."""
    gio = warehouse["people"]["gio"]
    clock_in(gio)

    order = apply_order_payload(onec_order(
        doc_number="90010", lines=[line("151776", "MOBIL - 05W40", 4)]
    ))
    position = Position.objects.get(order=order)
    picking.claim_position(gio, position.pk)
    scan_pack(gio, position, "151776", 4)

    recorded = set(
        AuditLog.objects.filter(entity_type="position", entity_id=str(position.pk))
        .values_list("action", flat=True)
    )

    assert {"claimed", "scanned"} <= recorded
    assert AuditLog.objects.filter(entity_type="order", action="created").exists()
    assert AuditLog.objects.filter(entity_type="shift", action="clocked_in").exists()

    assert_no_impossible_states()


def test_completing_every_position_completes_the_order(warehouse):
    """BR-05: the order finishes when its last position does, and only then."""
    people = warehouse["people"]
    gio, marco = people["gio"], people["marco"]
    clock_in(gio)
    clock_in(marco)

    order = apply_order_payload(onec_order(
        doc_number="90020",
        lines=[line("151776", "MOBIL - 05W40", 4), line("FOF-10091", "AMC - ფილტრი", 1)],
    ))
    oils = Position.objects.get(order=order, article_id="MOBIL~151776")
    parts = Position.objects.get(order=order, article_id="AMC~FOF-10091")

    picking.claim_position(gio, oils.pk)
    scan_pack(gio, oils, "151776", 4)
    order.refresh_from_db()
    assert order.status == OrderStatus.ACTIVE, "one team finishing is not the order finishing"

    picking.claim_position(marco, parts.pk)
    scan_pack(marco, parts, "FOF-10091", 1)
    order.refresh_from_db()

    assert order.status == OrderStatus.COMPLETED
    assert order.completed_at is not None
    assert OutboxEvent.objects.filter(event_type="order_completed").count() == 1, (
        "1C is told exactly once"
    )
    assert_no_impossible_states()
    assert_nothing_scanned_disappeared()


# --------------------------------------------------------------------------
# The database refuses impossible states outright
# --------------------------------------------------------------------------
#
# Written after trying to corrupt the database on purpose to prove the sweep
# above could detect it — and finding that several of those states cannot be
# created at all, because a constraint rejects the write. That is a stronger
# guarantee than a test: the sweep is the net for a constraint going missing,
# these are the constraints doing their job.


def _force(position, **fields):
    """Write straight to the row, bypassing every service rule."""
    Position.objects.filter(pk=position.pk).update(**fields)


@pytest.fixture
def one_position(warehouse):
    order = apply_order_payload(
        onec_order(doc_number="95001", lines=[line("151776", "MOBIL - 05W40", 4)])
    )
    return Position.objects.get(order=order)


def test_the_database_refuses_an_overpicked_position(one_position):
    """BR-40. Doc 02 §8: a `CheckConstraint` backs the service check up, "so an
    over-picked row cannot persist even from a defective service"."""
    from django.db.utils import IntegrityError

    with pytest.raises(IntegrityError):
        _force(one_position, qty_picked=99)


def test_the_database_refuses_a_pending_position_with_no_holder(one_position):
    """A lock nobody owns: it would sit in the queue looking claimable and
    refuse every claim, with no way to release it."""
    from django.db.utils import IntegrityError

    with pytest.raises(IntegrityError):
        _force(one_position, status=PositionStatus.PENDING, holder=None)


def test_the_database_refuses_a_position_that_requires_nothing(one_position):
    """A zero-quantity line is a line 1C should not have sent, and it would
    complete the instant it was claimed."""
    from django.db.utils import IntegrityError

    with pytest.raises(IntegrityError):
        _force(one_position, qty_required=0)


def test_the_database_refuses_two_pickers_holding_one_position(one_position, warehouse):
    """BR-02, from the index rather than from service code."""
    from django.db.utils import IntegrityError

    gio, levan = warehouse["people"]["gio"], warehouse["people"]["levan"]
    clock_in(gio)
    clock_in(levan)

    second = apply_order_payload(
        onec_order(doc_number="95002", lines=[line("151780", "MOBIL - 10W40", 4)])
    )
    other = Position.objects.get(order=second)

    picking.claim_position(gio, one_position.pk)

    # The service refuses it; so does the database if the service is bypassed.
    with pytest.raises(IntegrityError):
        _force(other, status=PositionStatus.PENDING, holder=gio)
