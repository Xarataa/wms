"""BR-88: a manager completes a position that cannot be scanned.

This is the one rule in the system that lets a unit leave the warehouse without
a scan behind it, so it is tested harder than its size suggests — most of what
follows is about what it must *refuse*.

The case it exists for is narrow on purpose. A picker who cannot find the
product reports "not found"; one who finds too few reports a shortage. Neither
needs a scan, so both were already answerable from the picker's own phone. What
had no answer was: the units are here, they are the right units, and the code
will not read.

**It is not a quantity override.** No quantity crosses the wire and none is
typed anywhere. The position closes at the quantity 1C asked for, which is what
keeps BR-03 intact.
"""

import pytest

from apps.accounts.services import clock_in
from apps.common.models import AuditLog
from apps.notifications.models import Notification
from apps.orders.models import OrderStatus, PositionStatus
from apps.picking.services import claim_position, manual_complete

pytestmark = pytest.mark.django_db


def sign_in(api, username="nino", password="manager-pass-1"):
    return api.post(
        "/api/auth/login", {"username": username, "password": password}, format="json"
    )


def test_br88_a_manager_completes_a_position_that_will_not_scan(api, manager, position):
    sign_in(api)

    response = api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "შტრიხკოდი დაზიანებულია, საქონელი თაროზეა"},
        format="json",
    )

    assert response.status_code == 200
    position.refresh_from_db()
    assert position.status == PositionStatus.COMPLETED
    # The quantity the order asked for, not one supplied by anybody.
    assert position.qty_picked == position.qty_required
    assert position.manually_completed_by_id == manager.id
    assert position.manually_completed_at is not None


def test_br88_the_quantity_cannot_be_chosen(api, manager, position):
    """BR-03 survives this rule because no number crosses the wire.

    A quantity sent anyway is ignored rather than honoured — the endpoint has no
    such field, and a manager who believes they can type "3 of 12" here would be
    wrong in a way that reaches 1C.
    """
    sign_in(api)

    api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "სკანერი არ კითხულობს", "qty": 3, "qtyPicked": 3},
        format="json",
    )

    position.refresh_from_db()
    assert position.qty_picked == position.qty_required


def test_br88_the_reason_is_mandatory(api, manager, position):
    """Without it, a year later this is indistinguishable from a scanned line —
    which is the moment somebody asks why the count was what it was."""
    sign_in(api)

    blank = api.post(
        f"/api/manager/positions/{position.pk}/complete", {"comment": "   "}, format="json"
    )

    assert blank.status_code == 400
    assert blank.json()["error"]["code"] == "COMMENT_REQUIRED"
    position.refresh_from_db()
    assert position.status != PositionStatus.COMPLETED


def test_br88_a_picker_cannot_do_this(api, oils_picker, clocked_in, position):
    """The authority is the point. A picker who could close their own position
    without scanning is BR-03 with extra steps."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "ვერ ვასკანერებ"},
        format="json",
    )

    assert response.status_code == 403
    position.refresh_from_db()
    assert position.status != PositionStatus.COMPLETED


def test_br88_it_releases_the_picker_holding_it(api, manager, oils_picker, position):
    """BR-02: the picker is standing at the shelf, locked to this position and
    unable to move to another one until it closes."""
    clock_in(oils_picker)
    claim_position(oils_picker, position.pk)
    sign_in(api)

    api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "ეტიკეტი გახეხილია"},
        format="json",
    )

    position.refresh_from_db()
    assert position.holder_id is None
    # And they are told, rather than watching the banner vanish unexplained.
    assert Notification.objects.filter(user=oils_picker).exists()


def test_br88_a_second_manager_cannot_complete_it_again(api, manager, position):
    """Two managers on the same phone call. The first record stands, and the
    second attempt must not overwrite who decided it."""
    sign_in(api)
    api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "პირველი"},
        format="json",
    )

    again = api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "მეორე"},
        format="json",
    )

    assert again.status_code == 409
    position.refresh_from_db()
    assert position.manual_reason == "პირველი"


def test_br88_units_on_their_way_back_to_the_shelf_cannot_be_completed(
    api, manager, position
):
    """BR-49: these units are going back on the shelf because 1C reduced the
    order. Completing them would count the same stock out of the door twice."""
    position.status = PositionStatus.RETURN_TO_SHELF
    position.save(update_fields=["status"])
    sign_in(api)

    response = api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "ვასრულებ"},
        format="json",
    )

    assert response.status_code == 409
    position.refresh_from_db()
    assert position.status == PositionStatus.RETURN_TO_SHELF


def test_br88_it_completes_the_order_when_it_is_the_last_position(api, manager, order):
    """The order has to close exactly as a scanned last position would close
    it, or 1C never learns the order is done."""
    sign_in(api)

    for position in order.positions.all():
        api.post(
            f"/api/manager/positions/{position.pk}/complete",
            {"comment": "სკანერი გაფუჭდა"},
            format="json",
        )

    order.refresh_from_db()
    assert order.status == OrderStatus.COMPLETED


def test_br88_it_is_visible_on_the_position_row(api, manager, position):
    """A completed position nobody scanned looks exactly like a scanned one
    unless the row says so — which is what makes the override safe to have."""
    sign_in(api)
    api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "შტრიხკოდი არ იკითხება"},
        format="json",
    )

    row = api.get(f"/api/manager/orders/{position.order_id}").json()["positions"][0]

    assert row["manuallyCompletedBy"] == manager.full_name
    assert row["manuallyCompletedAt"] is not None
    assert row["manualReason"] == "შტრიხკოდი არ იკითხება"


def test_br88_the_dashboard_counts_them(api, manager, position):
    """Not a queue to empty — a number that should stay near zero. A day of
    them means the scanner, the labels or the catalogue is failing and somebody
    is working around it one call at a time."""
    sign_in(api)
    before = api.get("/api/manager/dashboard").json()["attention"]["manuallyCompletedToday"]

    api.post(
        f"/api/manager/positions/{position.pk}/complete",
        {"comment": "ეტიკეტი აღარ იკითხება"},
        format="json",
    )

    after = api.get("/api/manager/dashboard").json()["attention"]["manuallyCompletedToday"]
    assert after == before + 1


def test_br88_it_is_written_to_the_audit_log(api, manager, position):
    """The audit trail is the only place this can be reconstructed from once
    the position row has been overwritten by a later 1C update."""
    manual_complete(position.pk, "ხელით", actor=manager)

    entry = AuditLog.objects.filter(
        entity_type="position", entity_id=str(position.pk), action="manually_completed"
    ).first()

    assert entry is not None
    assert entry.actor_id == manager.id
    assert entry.detail["reason"] == "ხელით"
    assert entry.detail["qty"] == position.qty_required


def test_br88_it_closes_the_report_the_position_was_blocked_by(api, manager, position,
                                                               oils_picker):
    """The line was collected, so a report saying it could not be is moot.

    **Not a manager closing a discrepancy by hand**, which BR-17 forbids and
    which has no endpoint. It is the report's own subject being satisfied: the
    position closes at the full quantity, so "not found" has stopped being true
    of it.

    Left open it was immortal — 1C has no reason to send an update for a line
    that is already satisfied, and BR-17 makes that the only other way out. The
    queue is a work list, so it was a permanent item nobody could act on.
    """
    from apps.picking.models import Discrepancy, DiscrepancyStatus
    from apps.picking.services import report_not_found

    clock_in(oils_picker)
    claim_position(oils_picker, position.pk)
    issue = report_not_found(oils_picker, position.pk)

    manual_complete(position.pk, "ეტიკეტი დაზიანებულია", actor=manager)

    discrepancy = Discrepancy.objects.get(pk=issue["issueId"])
    assert discrepancy.status == DiscrepancyStatus.RESOLVED
    # Its own source, so the trail says which of the two things happened.
    assert discrepancy.resolved_by_source == "manual_completion"


def test_br88_closing_a_report_is_written_to_the_audit_log(manager, position, oils_picker):
    """BR-31: the trail is where somebody reconstructs why the queue emptied."""
    from apps.picking.services import report_not_found

    clock_in(oils_picker)
    claim_position(oils_picker, position.pk)
    issue = report_not_found(oils_picker, position.pk)

    manual_complete(position.pk, "ეტიკეტი დაზიანებულია", actor=manager)

    entry = AuditLog.objects.filter(
        entity_type="discrepancy", entity_id=str(issue["issueId"]), action="resolved"
    ).first()
    assert entry is not None
    assert entry.actor_id == manager.id
    assert entry.detail["source"] == "manual_completion"


def test_br17_still_has_no_way_for_a_manager_to_close_a_report_directly(manager, position):
    """The guard above must not become a door. Closing a discrepancy is a
    consequence of collecting the line, never an action of its own."""
    from apps.picking import services as picking_services

    assert not hasattr(picking_services, "resolve_discrepancy")
    assert not hasattr(picking_services, "close_discrepancy")
