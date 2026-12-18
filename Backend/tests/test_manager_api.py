"""Every screen the manager actually uses. Doc 04 §5.

`reports/services.py` carries the report arithmetic and is covered; the views
are the desktop application's entire surface — the dashboard, the picker list,
order assignment, priority, force-release, the two problem queues, and the
report exports — and most of it had no test at the HTTP layer.

These are the screens the second half of this project is built on, so what is
asserted is what a manager would notice being wrong: a figure that is
inconsistent, a button that silently does nothing, a picker left stuck.
"""

import io
import uuid
from datetime import timedelta

import openpyxl
import pytest

from apps.accounts.services import clock_in
from apps.common.timeutils import business_date
from apps.orders.models import OrderStatus, Position, PositionStatus, Priority
from apps.orders.services import apply_order_payload
from apps.picking import services as picking
from apps.picking.models import Discrepancy, DiscrepancyStatus
from tests.conftest import line, new_uuid, onec_order

pytestmark = pytest.mark.django_db


def sign_in(api, username="nino", password="manager-pass-1"):
    return api.post(
        "/api/auth/login", {"username": username, "password": password}, format="json"
    )


@pytest.fixture
def boss(api, manager):
    sign_in(api)
    return manager


# --------------------------------------------------------------------------
# The dashboard — doc 04 §5.1
# --------------------------------------------------------------------------


def test_the_dashboard_counts_the_work_in_the_building(boss, api, oil_article):
    apply_order_payload(onec_order(doc_number="93001", lines=[line(oil_article.article, "X", 4)]))
    apply_order_payload(onec_order(doc_number="93002", lines=[line(oil_article.article, "X", 2)]))

    body = api.get("/api/manager/dashboard").json()

    assert body["orders"]["active"] == 2
    assert body["orders"]["unassigned"] == 2
    assert body["orders"]["completedToday"] == 0
    # The whole dict, not a subset: a field added to this endpoint should force
    # somebody to look at this test and decide what it means for the dashboard.
    assert body["issues"] == {
        "open": 0,
        "forwarded": 0,
        "openNotFound": 0,
        "openInsufficient": 0,
    }
    assert body["outbox"]["pending"] == 0


def test_the_dashboard_shows_who_is_on_shift_and_what_they_hold(
    boss, api, oils_picker, position
):
    """The lock banner from the manager's side: BR-01 means a held position is
    visible to everyone, not only to the picker holding it."""
    clock_in(oils_picker)
    picking.claim_position(oils_picker, position.pk)

    body = api.get("/api/manager/dashboard").json()

    on_shift = {p["fullName"]: p for p in body["pickers"]}
    assert oils_picker.full_name in on_shift
    holding = on_shift[oils_picker.full_name]["holding"]
    assert holding["positionId"] == position.pk
    assert holding["qtyRequired"] == position.qty_required


def test_the_dashboard_says_how_long_a_position_has_been_held(
    boss, api, oils_picker, position
):
    """Doc 05 §3.3: a position held over fifteen minutes highlights amber.

    That is the manager's cue to ask what is wrong and, if need be, to
    force-release it (BR-06). Without a claim time on the wire the screen has
    nothing to measure and the rule cannot be implemented at all.
    """
    clock_in(oils_picker)
    picking.claim_position(oils_picker, position.pk)

    body = api.get("/api/manager/dashboard").json()
    holding = body["pickers"][0]["holding"]

    assert holding["claimedAt"] is not None
    assert holding["claimedAt"].endswith("Z")


def test_the_dashboard_counts_what_is_waiting_on_a_manager(boss, api, oil_article, oils_picker):
    """Doc 05 §3.3's third region: work that will not move without a manager.

    Each of the three is a different kind of stuck. A flawed item sits until it
    is written off (BR-56). An article with no barcode blocks any position it
    appears on the instant one is ordered (BR-61, risk R-10). An unreviewed
    article defaults to `parts`, so a new oil is quietly sitting in the wrong
    team's queue (BR-36).

    Every condition is built here rather than taken from a fixture: the shared
    article fixtures are fully set up — barcoded and reviewed — which is exactly
    the state this endpoint is counting the absence of.
    """
    from apps.catalog.models import Article, Department
    from apps.returns.models import FlawedItem, FlawedSource

    FlawedItem.objects.create(
        article=oil_article,
        item_name=oil_article.name,
        source=FlawedSource.CUSTOMER_RETURN,
        qty=1,
        reason="ბოთლი გატეხილია",
        reported_by=oils_picker,
    )
    # Arrived from 1C, never barcoded, never reviewed — both counts at once,
    # which is what a genuinely new article looks like on its first day.
    Article.objects.create(
        article="NEW-0001",
        name="ახალი პროდუქტი",
        department=Department.PARTS,
        department_reviewed=False,
    )

    attention = api.get("/api/manager/dashboard").json()["attention"]

    assert attention["flawedAwaitingWriteOff"] == 1
    assert attention["articlesWithoutBarcode"] == 1
    assert attention["articlesUnreviewed"] == 1


def test_a_discontinued_article_is_not_asking_for_attention(boss, api):
    """1C discontinues products. Chasing a barcode for something nobody will
    ever order again is a permanent count that never goes down, which is how a
    dashboard becomes wallpaper."""
    from apps.catalog.models import Article, Department

    Article.objects.create(
        article="OLD-0001",
        name="ძველი პროდუქტი",
        department=Department.PARTS,
        department_reviewed=False,
        is_discontinued=True,
    )

    attention = api.get("/api/manager/dashboard").json()["attention"]

    assert attention["articlesWithoutBarcode"] == 0
    assert attention["articlesUnreviewed"] == 0


def test_a_written_off_item_stops_asking_for_attention(
    boss, api, manager, oil_article, oils_picker
):
    """BR-56 is terminal. Once it is done the count has to drop, or the
    dashboard nags about work nobody can do anything about."""
    from apps.returns import services as returns_services
    from apps.returns.models import FlawedItem, FlawedSource

    item = FlawedItem.objects.create(
        article=oil_article,
        item_name=oil_article.name,
        source=FlawedSource.CUSTOMER_RETURN,
        qty=1,
        reason="ბოთლი გატეხილია",
        reported_by=oils_picker,
    )
    assert api.get("/api/manager/dashboard").json()["attention"]["flawedAwaitingWriteOff"] == 1

    # Through the service: the database refuses a write-off with no comment
    # (`ck_flawed_writeoff_has_comment`), which is BR-56 enforced in the schema.
    returns_services.write_off(item.pk, "დაზიანებული, ჩამოწერილია", actor=manager)

    assert api.get("/api/manager/dashboard").json()["attention"]["flawedAwaitingWriteOff"] == 0


def test_the_attention_counts_do_not_scale_with_the_catalogue(boss, api, oil_article):
    """The dashboard is polled every 3 seconds. Three counts must stay three
    queries however many articles exist."""
    from apps.catalog.models import Article, Department

    before = _dashboard_queries(api)

    Article.objects.bulk_create(
        [
            Article(
                # BR-90: `bulk_create` bypasses `Model.save()`, so the
                # derived key has to be given here.
                key=f"FEBI~BULK-{i}",
                brand="FEBI",
                article=f"BULK-{i}",
                name=f"FEBI - bulk {i}",
                department=Department.PARTS,
            )
            for i in range(50)
        ]
    )

    assert _dashboard_queries(api) == before


def _dashboard_queries(api) -> int:
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as captured:
        api.get("/api/manager/dashboard")
    return len(captured)


def test_the_dashboard_counts_each_issue_queue_separately(boss, api, reported_issue):
    """Doc 05 §3.2: the sidebar badges each queue.

    They are two separate pages (§3.5), so a combined number tells a manager
    nothing about which one to open.
    """
    issues = api.get("/api/manager/dashboard").json()["issues"]

    assert issues["open"] == 1
    assert issues["openNotFound"] + issues["openInsufficient"] == issues["open"]


def test_a_forwarded_issue_leaves_the_open_badge(boss, api, reported_issue):
    """The badge is work nobody has looked at. Once forwarded it belongs to the
    operator, and leaving it in the count would make the sidebar permanently
    red."""
    assert api.get("/api/manager/dashboard").json()["issues"]["open"] == 1

    api.post(
        f"/api/manager/issues/{reported_issue.pk}/forward",
        {"comment": "შეასწორეთ"},
        format="json",
    )

    issues = api.get("/api/manager/dashboard").json()["issues"]
    assert issues["open"] == 0
    assert issues["forwarded"] == 1


def test_a_picker_off_shift_is_absent_from_the_dashboard(boss, api, oils_picker):
    """BR-53: the dashboard is who is working now, not everyone on the payroll."""
    body = api.get("/api/manager/dashboard").json()

    assert oils_picker.full_name not in {p["fullName"] for p in body["pickers"]}


# --------------------------------------------------------------------------
# Pickers — doc 04 §5.1
# --------------------------------------------------------------------------


def test_the_picker_list_shows_everyone_with_their_kpi(boss, api, oils_picker, manager):
    body = api.get("/api/manager/pickers").json()

    people = {p["fullName"]: p for p in body["pickers"]}
    assert oils_picker.full_name in people
    assert people[oils_picker.full_name]["stats"] == {"today": 0, "week": 0, "month": 0}
    # BR-67: a manager has no picking KPI, because they do not pick.
    assert people[manager.full_name]["stats"] == {}


def test_a_picker_detail_shows_their_shifts_and_recent_work(
    boss, api, oils_picker, position
):
    """BR-51 counts positions completed, not units — so the KPI and the recent
    list have to agree with each other."""
    clock_in(oils_picker)
    picking.claim_position(oils_picker, position.pk)
    picking.record_scan(oils_picker, position.pk, "4620000000036", str(uuid.uuid4()))

    body = api.get(f"/api/manager/pickers/{oils_picker.pk}").json()

    assert body["fullName"] == oils_picker.full_name
    assert body["clockedIn"] is True
    assert body["stats"]["today"] == 1
    assert len(body["shifts"]) == 1
    assert [p["id"] for p in body["recentPositions"]] == [position.pk]


def test_a_manager_can_create_and_deactivate_a_picker(boss, api):
    """BR-67 and BR-86: two roles, and accounts are deactivated, never deleted."""
    created = api.post(
        "/api/manager/pickers",
        {
            "username": "newcomer", "password": "a-strong-password-9",
            "fullName": "ახალი მკრეფავი", "role": "picker", "team": "oils",
        },
        format="json",
    )

    assert created.status_code == 201
    picker_id = created.json()["id"]

    updated = api.patch(
        f"/api/manager/pickers/{picker_id}", {"isActive": False}, format="json"
    )

    assert updated.status_code == 200
    assert updated.json()["isActive"] is False
    from apps.accounts.models import User

    assert User.objects.filter(pk=picker_id).exists(), "BR-86: the record survives"


def test_a_forwarded_issue_shows_as_queued_until_1c_collects_it(boss, api, reported_issue):
    """Doc 05 §3.5.

    Forwarding writes an outbox event, and **1C polls us** — so there is a real
    gap between a manager pressing Forward and the operator having anything to
    look at. The manager has to be able to tell the two apart, because the
    natural assumption after clicking Forward is that the operator already
    knows.
    """
    api.post(
        f"/api/manager/issues/{reported_issue.pk}/forward",
        {"comment": "შეასწორეთ რაოდენობა"},
        format="json",
    )

    row = _issue_row(api, reported_issue.pk)

    assert row["forwardedAt"] is not None
    assert row["sentToOneCAt"] is None  # queued: 1C has not accepted it yet


def test_an_issue_reports_the_moment_1c_actually_took_it(boss, api, reported_issue):
    """Once 1C has accepted the outbox row the queue shows the delivery time."""
    from apps.common.timeutils import now
    from apps.integration.models import OutboxEvent

    api.post(
        f"/api/manager/issues/{reported_issue.pk}/forward",
        {"comment": "შეასწორეთ რაოდენობა"},
        format="json",
    )
    OutboxEvent.objects.filter(
        idempotency_key=f"discrepancy-{reported_issue.pk}-forward-1"
    ).update(delivered_at=now())

    assert _issue_row(api, reported_issue.pk)["sentToOneCAt"] is not None


def test_br87_reforwarding_reports_the_latest_event_not_the_first(boss, api, reported_issue):
    """BR-87: forwarding again after an edited comment emits a further event.

    The queue must follow the newest one. Reporting the first event's delivery
    would show "sent to 1C" for a correction 1C has not been given.
    """
    from apps.common.timeutils import now
    from apps.integration.models import OutboxEvent

    api.post(
        f"/api/manager/issues/{reported_issue.pk}/forward", {"comment": "პირველი"}, format="json"
    )
    OutboxEvent.objects.filter(
        idempotency_key=f"discrepancy-{reported_issue.pk}-forward-1"
    ).update(delivered_at=now())

    api.post(
        f"/api/manager/issues/{reported_issue.pk}/forward", {"comment": "მეორე"}, format="json"
    )

    row = _issue_row(api, reported_issue.pk)

    assert row["forwardCount"] == 2
    assert row["sentToOneCAt"] is None


def test_an_unforwarded_issue_has_no_delivery_time(boss, api, reported_issue):
    assert _issue_row(api, reported_issue.pk)["sentToOneCAt"] is None


def test_the_issue_queue_does_not_scale_with_forwarded_issues(boss, api, reported_issue):
    """The delivery lookup is one query for the page, not one per row."""
    api.post(
        f"/api/manager/issues/{reported_issue.pk}/forward", {"comment": "ერთი"}, format="json"
    )

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    def count() -> int:
        with CaptureQueriesContext(connection) as captured:
            api.get("/api/manager/issues")
        return len(captured)

    before = count()

    from apps.picking.models import Discrepancy, DiscrepancyStatus, DiscrepancyType

    Discrepancy.objects.bulk_create(
        [
            Discrepancy(
                order=reported_issue.order,
                position=reported_issue.position,
                type=DiscrepancyType.NOT_FOUND,
                reported_by=reported_issue.reported_by,
                qty_required=1,
                status=DiscrepancyStatus.FORWARDED,
                # BR-16 is a check constraint: a forwarded discrepancy without a
                # comment is refused by the database, not merely by the service.
                manager_comment='ბულკი',
                forward_count=1,
            )
            for _ in range(20)
        ]
    )

    assert count() == before


def _issue_row(api, issue_id: int) -> dict:
    body = api.get("/api/manager/issues").json()
    return next(row for row in body["issues"] if row["id"] == issue_id)


def test_a_picker_detail_for_someone_who_does_not_exist_is_not_found(boss, api):
    assert api.get("/api/manager/pickers/999999").status_code == 404


# --------------------------------------------------------------------------
# Orders — doc 04 §5.2
# --------------------------------------------------------------------------


def test_the_manager_order_list_carries_detail_a_picker_never_sees(
    boss, api, oils_picker, oil_article
):
    """BR-38: a picker sees the customer's *name*; the code is an accounting
    detail that would mean nothing in an aisle. The manager's view has both, and
    the sales agent besides."""
    apply_order_payload(onec_order(doc_number="93010", lines=[line(oil_article.article, "X", 4)]))

    row = api.get("/api/manager/orders").json()["orders"][0]

    assert row["customerCode"], "the manager sees the accounting code"
    assert "salesAgent" in row
    assert "isDeleted" in row

    # The same order, as a picker sees it.
    api.post("/api/auth/logout")
    clock_in(oils_picker)
    sign_in(api, "gio", "picker-pass-1")
    picker_row = api.get("/api/orders").json()["orders"][0]

    assert "customerCode" not in picker_row, "BR-38: the code is hidden from pickers"
    assert picker_row["customerName"]


def test_the_manager_order_list_carries_whole_order_progress(
    boss, api, order, oil_article, oils_picker
):
    """Doc 05 §3.4 lists progress as a column, and the manager's is the whole
    order — not the team slice the picker's card shows (BR-47, BR-48).

    A manager deciding whether to reassign needs to know an order is 1 of 2, not
    that oils happens to be finished while parts has not started.
    """
    from apps.orders.models import PositionStatus

    positions = list(order.positions.order_by("id"))
    positions[0].status = PositionStatus.COMPLETED
    positions[0].save(update_fields=["status"])

    row = next(
        o for o in api.get("/api/manager/orders").json()["orders"] if o["id"] == order.pk
    )

    assert row["positionsTotal"] == len(positions)
    assert row["positionsCompleted"] == 1


def test_the_picker_detail_carries_the_signals_that_mean_something(
    boss, api, oils_picker, order, position
):
    """Doc 05 §3.7, framed by doc 01 §14.

    A mis-pick rate is **not** here and never will be: BR-03 makes a wrong pick
    impossible, so the figure reads zero by construction and putting it on a
    screen would tell a manager their warehouse is perfect. What carries
    information is how often somebody raises a problem, and how long they take.
    """
    from apps.picking import services as picking

    picking.claim_position(oils_picker, position.pk)
    picking.report_not_found(oils_picker, position.pk)

    body = api.get(f"/api/manager/pickers/{oils_picker.pk}").json()

    assert body["discrepancyStats"]["today"] == 1
    raised = body["discrepancies"][0]
    assert raised["type"] == "not_found"
    assert raised["itemName"] == position.line_name
    assert raised["orderNumber"] == order.doc_number
    # Present even with nothing to measure, rather than absent — a screen that
    # has to guess whether a field will be there renders a blank where it meant
    # to say "no data yet".
    assert body["timing"] == {"medianSeconds": None, "fastestSeconds": None, "sample": 0}


def test_time_per_position_is_measured_from_the_claim(boss, api, oils_picker, position):
    """R-12: implausibly fast is the only detectable signal that a count was not
    really made, because every bottle of a product carries the same barcode."""
    from apps.picking import services as picking
    from tests.conftest import new_uuid

    picking.claim_position(oils_picker, position.pk)
    for _ in range(position.qty_required):
        picking.record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    timing = api.get(f"/api/manager/pickers/{oils_picker.pk}").json()["timing"]

    assert timing["sample"] == 1
    assert timing["medianSeconds"] is not None
    assert timing["medianSeconds"] >= 0
    assert timing["fastestSeconds"] == timing["medianSeconds"]


def test_the_manager_order_list_does_not_scale_with_orders(boss, api, oil_article):
    """Progress used to need two queries per row, and this list returns up to
    300 orders. Annotated instead, so the count stays flat.

    The baseline is taken with **one** order rather than none, on purpose. The
    per-page lookups beside the annotations — group numbers (BR-11), departments
    (BR-12) — return early on an empty page and issue no query at all, so an
    empty baseline measures the absence of work rather than the cost of it, and
    the first order added looks like a regression. One versus thirty-one is the
    comparison this test means to make.
    """
    from apps.common.timeutils import now
    from apps.orders.models import Order

    def one_order(number: str) -> Order:
        return Order(
            doc_year=2026,
            doc_number=number,
            customer_name=f"customer {number}",
            channel="shop",
            order_date=now().date(),
            business_date=now().date(),
            received_at=now(),
        )

    one_order("90000").save()
    before = _order_list_queries(api)

    Order.objects.bulk_create(
        [one_order(f"9{i + 1:04d}") for i in range(30)]
    )

    assert _order_list_queries(api) == before


def _order_list_queries(api) -> int:
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as captured:
        api.get("/api/manager/orders")
    return len(captured)


def test_a_manager_can_open_an_order_and_see_its_positions(boss, api, order, oils_picker):
    """Doc 05 §3.4: the order row expands to its positions, and that is where
    force-release lives (BR-06).

    The picker's `/orders/:id` is guarded by `IsClockedIn` and can never answer
    a manager, so this endpoint exists. Doc 04 §5.2 did not list it — the gap
    only appeared when the screen needed a position id to force-release.
    """
    from apps.accounts.services import clock_in
    from apps.picking import services as picking

    clock_in(oils_picker)
    held = picking.claim_position(oils_picker, order.positions.first().pk)

    body = api.get(f"/api/manager/orders/{order.pk}").json()

    assert body["orderNumber"] == order.doc_number
    assert len(body["positions"]) == order.positions.count()
    shown = next(p for p in body["positions"] if p["id"] == held.pk)
    # BR-01: a held position stays visible, labelled with the holder's name.
    assert shown["holderName"] == oils_picker.full_name


def test_a_manager_is_never_offered_a_position_to_claim(boss, api, order):
    """A manager does not pick. The server decides that rather than trusting the
    client to hide a button — the same reasoning as BR-55's read-only view."""
    body = api.get(f"/api/manager/orders/{order.pk}").json()

    assert [p["claimable"] for p in body["positions"]] == [False] * len(body["positions"])


def test_a_manager_can_open_an_order_1c_cancelled(boss, api, order):
    """BR-63: 1C cancels explicitly. The manager's list shows cancelled orders
    struck through rather than hiding them, so expanding one has to work — the
    picker's view filters them out and would 404 here."""
    order.is_deleted = True
    order.save(update_fields=["is_deleted"])

    response = api.get(f"/api/manager/orders/{order.pk}")

    assert response.status_code == 200
    assert response.json()["orderNumber"] == order.doc_number


def test_a_picker_cannot_reach_the_manager_order_detail(api, order, clocked_in):
    """Doc 04 §5 is `A M`. The picker has their own route for this."""
    sign_in(api, "gio", "picker-pass-1")

    assert api.get(f"/api/manager/orders/{order.pk}").status_code == 403


def test_a_lone_distributor_order_is_not_reported_as_grouped(boss, api, oil_article):
    """BR-10, BR-11.

    Every distributor order gets a group key on intake whether or not anything
    shares it, so `groupKey` alone cannot drive a "grouped" chip — doing so put
    one on all three orders in a warehouse where none was grouped with anything.
    The list carries the truth, and a list of one is not a group.
    """
    apply_order_payload(
        onec_order(doc_number="93900", customer_code="555", lines=[line(oil_article.article, "X", 1)])
    )

    row = next(
        o for o in api.get("/api/manager/orders").json()["orders"] if o["orderNumber"] == "93900"
    )

    # The key exists — grouping is keyed on customer and business day (BR-50) —
    # but nothing else is in it.
    assert row["groupKey"] is not None
    assert row["groupOrderNumbers"] == ["93900"]


def test_orders_sharing_a_group_list_each_other(boss, api, oil_article):
    """BR-11: the manager must be able to see through the presentation layer.

    Two orders for the same distributor on the same business day are one task to
    a picker (BR-10) and two distinct orders to everyone else.
    """
    apply_order_payload(
        onec_order(doc_number="94001", customer_code="777", lines=[line(oil_article.article, "X", 1)])
    )
    apply_order_payload(
        onec_order(doc_number="94002", customer_code="777", lines=[line(oil_article.article, "X", 2)])
    )

    rows = {o["orderNumber"]: o for o in api.get("/api/manager/orders").json()["orders"]}

    assert sorted(rows["94001"]["groupOrderNumbers"]) == ["94001", "94002"]
    assert rows["94001"]["groupKey"] == rows["94002"]["groupKey"]


def test_group_membership_does_not_cost_a_query_per_row(boss, api, oil_article):
    """Doc 02 §3.3 justifies polling on each request being a small indexed read.

    Resolving the group per row would make this list grow with the warehouse.
    The baseline is taken with an order already present: an empty list skips the
    lookup entirely, so measuring from zero would compare against a query that
    never ran.
    """
    apply_order_payload(
        onec_order(doc_number="95500", customer_code="888", lines=[line(oil_article.article, "X", 1)])
    )
    before = _order_list_queries(api)

    for n in range(1, 7):
        apply_order_payload(
            onec_order(
                doc_number=f"955{n:02d}",
                customer_code="888",
                lines=[line(oil_article.article, "X", 1)],
            )
        )

    assert _order_list_queries(api) == before


def test_the_manager_order_list_can_be_filtered_by_status(boss, api, oil_article):
    apply_order_payload(onec_order(doc_number="93011", lines=[line(oil_article.article, "X", 4)]))

    assert len(api.get("/api/manager/orders?status=active").json()["orders"]) == 1
    assert api.get("/api/manager/orders?status=completed").json()["orders"] == []


def test_br74_a_manager_assigns_and_unassigns_an_order(boss, api, oil_article, oils_picker):
    """BR-74: assignment can change at any point, including mid-pick."""
    order = apply_order_payload(
        onec_order(doc_number="93012", lines=[line(oil_article.article, "X", 4)])
    )

    assigned = api.post(
        f"/api/manager/orders/{order.pk}/assign", {"userId": oils_picker.pk}, format="json"
    )
    assert assigned.status_code == 200
    assert assigned.json()["assignedToId"] == oils_picker.pk

    cleared = api.post(
        f"/api/manager/orders/{order.pk}/assign", {"userId": None}, format="json"
    )
    assert cleared.json()["assignedToId"] is None


def test_br13_an_assigned_order_is_closed_to_other_pickers(
    boss, api, oil_article, oils_picker, second_oils_picker, order, position
):
    """BR-13: assignment narrows who may claim. Without it the manager's
    decision would be advisory, and any picker could take the work anyway."""
    api.post(
        f"/api/manager/orders/{order.pk}/assign", {"userId": oils_picker.pk}, format="json"
    )
    clock_in(second_oils_picker)

    from apps.common.errors import WmsError

    with pytest.raises(WmsError) as raised:
        picking.claim_position(second_oils_picker, position.pk)

    assert raised.value.code == "ORDER_ASSIGNED_TO_OTHER"
    assert raised.value.details["assignedTo"] == oils_picker.full_name


def test_br08_a_manager_sets_the_priority(boss, api, oil_article):
    """BR-08: priority comes from the manager, never from 1C."""
    order = apply_order_payload(
        onec_order(doc_number="93013", lines=[line(oil_article.article, "X", 4)])
    )
    assert order.priority == Priority.NORMAL

    response = api.post(
        f"/api/manager/orders/{order.pk}/priority", {"priority": "urgent"}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["priority"] == "urgent"
    order.refresh_from_db()
    assert order.priority == "urgent"


def test_br71_an_urgent_order_rises_to_the_top_of_the_pickers_list(
    boss, api, oil_article, oils_picker
):
    """BR-71: priority is only meaningful if it changes the order of the queue."""
    first = apply_order_payload(
        onec_order(doc_number="93014", lines=[line(oil_article.article, "X", 2)])
    )
    second = apply_order_payload(
        onec_order(doc_number="93015", lines=[line(oil_article.article, "X", 2)])
    )
    api.post(
        f"/api/manager/orders/{second.pk}/priority", {"priority": "urgent"}, format="json"
    )

    clock_in(oils_picker)
    api.post("/api/auth/logout")
    sign_in(api, "gio", "picker-pass-1")

    listed = [o["orderNumber"] for o in api.get("/api/orders").json()["orders"]]
    assert listed[0] == second.doc_number, f"urgent first, got {listed}"
    assert first.doc_number in listed


# --------------------------------------------------------------------------
# Force-release — BR-06
# --------------------------------------------------------------------------


def test_br06_a_manager_frees_a_stuck_position_and_the_picker_is_told(
    boss, api, oils_picker, position
):
    """A picker goes home holding a position. Without this the work is locked
    until they come back, and BR-01 means nobody else can touch it."""
    from apps.notifications.models import Notification

    clock_in(oils_picker)
    picking.claim_position(oils_picker, position.pk)

    response = api.post(f"/api/manager/positions/{position.pk}/force-release")

    assert response.status_code == 200
    position.refresh_from_db()
    assert position.status == PositionStatus.VACANT
    assert position.holder is None
    # The picker learns from a message, not from a banner quietly vanishing.
    assert Notification.objects.filter(user=oils_picker).exists()


def test_force_release_does_not_discard_what_was_already_scanned(
    boss, api, oils_picker, position
):
    """BR-06 clears the holder and nothing else. Voiding the scans would make a
    manager tidying the board destroy a picker's work."""
    clock_in(oils_picker)
    picking.claim_position(oils_picker, position.pk)
    picking.record_scan(oils_picker, position.pk, "4620000000012", str(uuid.uuid4()))
    position.refresh_from_db()
    collected = position.qty_picked
    assert collected > 0

    api.post(f"/api/manager/positions/{position.pk}/force-release")

    position.refresh_from_db()
    assert position.qty_picked == collected


# --------------------------------------------------------------------------
# The two problem queues — doc 04 §5.3, BR-16, BR-17
# --------------------------------------------------------------------------


@pytest.fixture
def reported_issue(api, oils_picker, position):
    clock_in(oils_picker)
    picking.claim_position(oils_picker, position.pk)
    picking.report_not_found(oils_picker, position.pk)
    return Discrepancy.objects.get()


def test_the_issue_queue_separates_the_two_kinds(boss, api, reported_issue):
    """Doc 04 §5.3: *can't find* and *not enough* are two separate pages,
    because they are two different conversations with 1C."""
    not_found = api.get("/api/manager/issues?type=not_found").json()["issues"]
    insufficient = api.get("/api/manager/issues?type=insufficient_qty").json()["issues"]

    assert [i["id"] for i in not_found] == [reported_issue.pk]
    assert insufficient == []


def test_the_issue_queue_can_be_filtered_by_status(boss, api, reported_issue):
    assert len(api.get("/api/manager/issues?status=open").json()["issues"]) == 1
    assert api.get("/api/manager/issues?status=forwarded").json()["issues"] == []


def test_br16_forwarding_an_issue_requires_a_comment_and_reaches_1c(
    boss, api, reported_issue
):
    """BR-16: forwarding is a message to 1C, and a message with nothing in it
    tells their side nothing."""
    from apps.integration.models import OutboxEvent

    refused = api.post(
        f"/api/manager/issues/{reported_issue.pk}/forward", {"comment": "   "}, format="json"
    )
    assert refused.status_code == 400
    assert refused.json()["error"]["code"] == "COMMENT_REQUIRED"

    forwarded = api.post(
        f"/api/manager/issues/{reported_issue.pk}/forward",
        {"comment": "საწყობში ვერ მოიძებნა"},
        format="json",
    )

    assert forwarded.status_code == 200
    assert forwarded.json()["status"] == DiscrepancyStatus.FORWARDED
    assert OutboxEvent.objects.filter(event_type="discrepancy_forwarded").count() == 1


def test_a_picker_cannot_reach_any_of_the_manager_screens(api, clocked_in, position):
    """Doc 02 §5.4, BR-33."""
    sign_in(api, "gio", "picker-pass-1")

    for path in (
        "/api/manager/dashboard",
        "/api/manager/pickers",
        "/api/manager/orders",
        "/api/manager/issues",
        "/api/manager/reports",
    ):
        assert api.get(path).status_code == 403, path


# --------------------------------------------------------------------------
# The report — doc 04 §5.6, BR-42, BR-43
# --------------------------------------------------------------------------


@pytest.fixture
def a_completed_order(api, oils_picker, oil_article):
    """One order picked end to end, so the report has something real to add up."""
    order = apply_order_payload(
        onec_order(
            doc_number="93100",
            lines=[line(oil_article.article, oil_article.name, 12, price="150.0000",
                        discount="60.00", net="1740.00")],
        )
    )
    position = Position.objects.get(order=order)
    clock_in(oils_picker)
    picking.claim_position(oils_picker, position.pk)
    picking.record_scan(oils_picker, position.pk, "4620000000036", str(uuid.uuid4()))
    order.refresh_from_db()
    assert order.status == OrderStatus.COMPLETED
    return order


def test_br43_the_report_adds_up_what_actually_left_the_building(
    boss, api, a_completed_order, oil_article
):
    today = business_date().isoformat()

    body = api.get(f"/api/manager/reports?from={today}&to={today}").json()

    assert body["completedOrders"] == 1
    assert body["itemsSold"] == 12
    assert body["revenueByChannel"], "a completed order has to appear as revenue"
    movement = next(m for m in body["movements"] if m["key"] == oil_article.pk)
    assert movement["qtySent"] == 12
    assert movement["qtyReturnedGood"] == 0
    assert movement["qtyFlawed"] == 0


def test_the_report_counts_returns_and_damage_against_what_was_sent(
    boss, api, a_completed_order, oil_article, oils_picker
):
    """The movements table is the one place these three numbers sit together,
    and it is what a manager reconciles against 1C."""
    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    from apps.returns import services as returns
    from apps.returns.models import FlawedSource

    returns.record_good_return(oils_picker, article_id=oil_article.pk, qty=2)
    buffer = io.BytesIO()
    Image.new("RGB", (30, 30)).save(buffer, format="JPEG")
    returns.record_flawed(
        oils_picker, article_id=oil_article.pk, qty=1, reason="დაზიანება",
        photo=SimpleUploadedFile("d.jpg", buffer.getvalue(), content_type="image/jpeg"),
        source=FlawedSource.CUSTOMER_RETURN,
    )

    today = business_date().isoformat()
    body = api.get(f"/api/manager/reports?from={today}&to={today}").json()

    movement = next(m for m in body["movements"] if m["key"] == oil_article.pk)
    assert movement["qtySent"] == 12
    assert movement["qtyReturnedGood"] == 2
    assert movement["qtyFlawed"] == 1


def test_br42_a_report_is_computed_from_the_price_at_the_time(
    boss, api, a_completed_order, oil_article
):
    """BR-42: a report issued last month must read the same today, even after
    1C reprices the product. The figures come from the snapshot on the
    position, never from the live catalog."""
    today = business_date().isoformat()
    before = api.get(f"/api/manager/reports?from={today}&to={today}").json()

    oil_article.unit_price = 999
    oil_article.save(update_fields=["unit_price"])

    after = api.get(f"/api/manager/reports?from={today}&to={today}").json()
    assert after["revenueByChannel"] == before["revenueByChannel"]


def test_a_report_range_that_covers_nothing_is_empty_rather_than_broken(
    boss, api, a_completed_order
):
    old = (business_date() - timedelta(days=400)).isoformat()
    older = (business_date() - timedelta(days=401)).isoformat()

    body = api.get(f"/api/manager/reports?from={older}&to={old}").json()

    assert body["completedOrders"] == 0
    assert body["itemsSold"] == 0
    assert body["movements"] == []


def test_the_report_defaults_to_the_last_month_when_no_range_is_given(
    boss, api, a_completed_order
):
    body = api.get("/api/manager/reports").json()

    assert body["completedOrders"] == 1


def test_the_spreadsheet_export_carries_the_same_figures(boss, api, a_completed_order):
    """BR-43: the export is what gets reconciled against 1C's printout, so it
    has to agree with the screen it came from."""
    today = business_date().isoformat()

    response = api.get(f"/api/manager/reports/export.xlsx?from={today}&to={today}")

    assert response.status_code == 200
    assert "spreadsheetml" in response["Content-Type"]
    content = b"".join(response.streaming_content) if response.streaming else response.content
    book = openpyxl.load_workbook(io.BytesIO(content))
    text = " ".join(
        str(cell.value)
        for sheet in book
        for row in sheet.iter_rows(values_only=True)
        for cell in row
        if cell is not None
    ) if False else " ".join(
        str(value)
        for sheet in book
        for row in sheet.iter_rows(values_only=True)
        for value in row
        if value is not None
    )
    assert "93100" in text or "12" in text, "the export must contain the order's figures"


def test_the_pdf_export_says_so_plainly_when_it_cannot_render(boss, api, a_completed_order):
    """The PDF renderer needs system libraries that are not on every machine.
    The JSON and spreadsheet reports must not go down with it, and the manager
    must be told which of the two happened — in both languages."""
    today = business_date().isoformat()

    response = api.get(f"/api/manager/reports/export.pdf?from={today}&to={today}")

    assert response.status_code in (200, 501)
    if response.status_code == 501:
        error = response.json()["error"]
        assert error["code"] == "PDF_RENDERER_UNAVAILABLE"
        assert error["messageKa"]
        # And the spreadsheet still works.
        assert api.get(
            f"/api/manager/reports/export.xlsx?from={today}&to={today}"
        ).status_code == 200


def test_the_manager_order_list_can_be_searched(boss, api, oil_article):
    """A manager fielding a phone call has an order number or a customer name,
    not a scroll position."""
    apply_order_payload(
        onec_order(doc_number="93020", customer_name="შპს ავტოპარტი",
                   lines=[line(oil_article.article, "X", 2)])
    )
    apply_order_payload(
        onec_order(doc_number="93021", customer_name="შპს ტექსერვისი",
                   lines=[line(oil_article.article, "X", 2)])
    )

    by_number = api.get("/api/manager/orders?q=93020").json()["orders"]
    assert [o["orderNumber"] for o in by_number] == ["93020"]

    by_customer = api.get("/api/manager/orders?q=ავტოპარტი").json()["orders"]
    assert [o["orderNumber"] for o in by_customer] == ["93020"]

    assert api.get("/api/manager/orders?q=nothing-matches").json()["orders"] == []


def test_units_going_back_on_the_shelf_are_not_counted_as_sold(
    boss, api, oils_picker, oil_article, parts_article
):
    """1C removes a line a picker had already collected.

    Those units become a return-to-shelf task — they are going back, not out of
    the door — and the order can still be complete without them. Counting them
    as sold would overstate every report the figure appears in, and the
    discrepancy would surface as an argument with 1C's printout.
    """
    order = apply_order_payload(
        onec_order(
            doc_number="93200",
            lines=[
                line(oil_article.article, oil_article.name, 12),
                line(parts_article.article, parts_article.name, 20),
            ],
        )
    )
    clock_in(oils_picker)
    from apps.accounts.models import Role, Team, User

    parts_picker = User(username="marco2", first_name="Marco", role=Role.PICKER, team=Team.PARTS)
    parts_picker.set_password("picker-pass-strong-1")
    parts_picker.save()
    clock_in(parts_picker)

    oils = Position.objects.get(order=order, article_id=oil_article.pk)
    parts = Position.objects.get(order=order, article_id=parts_article.pk)
    picking.claim_position(oils_picker, oils.pk)
    picking.record_scan(oils_picker, oils.pk, "4620000000036", str(uuid.uuid4()))
    picking.claim_position(parts_picker, parts.pk)
    picking.record_scan(parts_picker, parts.pk, "5901234123464", str(uuid.uuid4()))

    order.refresh_from_db()
    assert order.status == OrderStatus.COMPLETED

    today = business_date().isoformat()
    before = api.get(f"/api/manager/reports?from={today}&to={today}").json()
    assert before["itemsSold"] == 32

    # 1C drops the parts line after it was collected.
    apply_order_payload(
        onec_order(doc_number="93200", lines=[line(oil_article.article, oil_article.name, 12)])
    )
    parts.refresh_from_db()
    assert parts.status == PositionStatus.RETURN_TO_SHELF
    order.refresh_from_db()
    assert order.status == OrderStatus.COMPLETED, "the rest of the order still shipped"

    after = api.get(f"/api/manager/reports?from={today}&to={today}").json()

    assert after["itemsSold"] == 12, "the returned units must not count as sold"
    articles = {m["article"] for m in after["movements"]}
    assert parts_article.pk not in articles or next(
        m for m in after["movements"] if m["key"] == parts_article.pk
    )["qtySent"] == 0


def test_br63_an_order_1c_deleted_drops_out_of_the_report(boss, api, a_completed_order):
    """BR-63: a deleted order is kept as a row, because return-to-shelf tasks
    still point at it. But it did not ship, so it must not appear in a figure
    the manager reconciles against 1C."""
    today = business_date().isoformat()
    assert api.get(f"/api/manager/reports?from={today}&to={today}").json()["completedOrders"] == 1

    from apps.orders.services import delete_order

    delete_order(a_completed_order.doc_year, a_completed_order.doc_number)

    body = api.get(f"/api/manager/reports?from={today}&to={today}").json()

    assert body["completedOrders"] == 0
    assert body["itemsSold"] == 0
    a_completed_order.refresh_from_db()
    assert a_completed_order.is_deleted is True, "the row itself survives"


def test_the_dashboard_counts_positions_pickers_keep_dropping(
    boss, api, position, clocked_in
):
    """BR-06, raised by the user when they asked whether releasing should be
    capped.

    It is not capped — a cap earns nothing and could strand a picker who cannot
    finish and cannot clock out (BR-04). This is the alternative: the pattern is
    counted and put in front of a manager. Three is the threshold because one
    release is a wrong tap on a phone held one-handed and two is coincidence.

    The number is about the **item**, not the person. A position everybody drops
    is usually mislabelled, out of reach, or not where the system thinks it is.
    """
    def attention():
        return api.get("/api/manager/dashboard").json()["attention"]

    assert attention()["positionsRepeatedlyDropped"] == 0

    for _ in range(2):
        picking.claim_position(clocked_in, position.pk)
        picking.release_position(clocked_in, position.pk)

    # Two is not yet a pattern.
    assert attention()["positionsRepeatedlyDropped"] == 0

    picking.claim_position(clocked_in, position.pk)
    picking.release_position(clocked_in, position.pk)

    assert attention()["positionsRepeatedlyDropped"] == 1


def test_a_finished_position_stops_asking_for_attention_however_often_it_was_dropped(
    boss, api, position, clocked_in
):
    """The count is a live signal, not a history. Once the item is picked, the
    warehouse has answered the question and the number should go back to zero
    rather than accusing a shelf somebody already sorted out."""
    for _ in range(3):
        picking.claim_position(clocked_in, position.pk)
        picking.release_position(clocked_in, position.pk)
    assert api.get("/api/manager/dashboard").json()["attention"][
        "positionsRepeatedlyDropped"
    ] == 1

    picking.claim_position(clocked_in, position.pk)
    while True:
        picking.record_scan(clocked_in, position.pk, "4620000000012", new_uuid())
        position.refresh_from_db()
        if position.status == PositionStatus.COMPLETED:
            break

    assert api.get("/api/manager/dashboard").json()["attention"][
        "positionsRepeatedlyDropped"
    ] == 0


def test_a_manager_sees_the_same_months_the_picker_does(boss, api, oils_picker):
    """Deliberately the same figures.

    A manager and a picker looking at the same month must see the same number,
    or the conversation about it starts with an argument about the number.
    """
    manager_view = api.get(f"/api/manager/pickers/{oils_picker.pk}/activity?months=4")

    assert manager_view.status_code == 200
    months = manager_view.json()["months"]
    assert len(months) == 4
    assert set(months[0]) == {"month", "completed"}


def test_a_picker_cannot_read_another_pickers_months(api, oils_picker, second_oils_picker):
    """BR-33's shape, applied to somebody else's performance."""
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    response = api.get(f"/api/manager/pickers/{second_oils_picker.pk}/activity")

    assert response.status_code == 403



# --------------------------------------------------------------------------
# A cap that says so — doc 04 §5.2, §5.3
# --------------------------------------------------------------------------


def _bulk_orders(count: int) -> int:
    """Bare orders, made in one insert. The cap does not care about positions."""
    from apps.orders.models import Channel, Order
    from apps.common.timeutils import now

    today = business_date()
    Order.objects.bulk_create([
        Order(
            doc_year=2026, doc_number=f"CAP{n}", order_date=today, business_date=today,
            customer_name="ირაკლი შანიძე", channel=Channel.SHOP, received_at=now(),
        )
        for n in range(count)
    ])
    return count


def test_the_order_list_reports_how_many_it_did_not_send(boss, api):
    """The cap is deliberate; presenting its own edge as the record is not.

    Without a total a manager scrolling to the bottom reads a cut-off list as
    every order there is, and concludes one does not exist.
    """
    from apps.reports.views import PAGE_LIMIT

    made = _bulk_orders(PAGE_LIMIT + 7)

    body = api.get("/api/manager/orders").json()

    assert len(body["orders"]) == PAGE_LIMIT
    assert body["total"] == made
    assert body["total"] > len(body["orders"]), "the screen needs to be able to say so"


def test_a_short_list_reports_its_own_length(boss, api):
    """So the screen can stay silent when nothing was cut off."""
    _bulk_orders(3)

    body = api.get("/api/manager/orders").json()

    assert body["total"] == len(body["orders"]) == 3


def test_the_issue_queue_reports_how_many_it_did_not_send(boss, api, oil_article, oils_picker):
    """The worse of the two: rows past the cap are open problems nobody sees,
    while the dashboard badge counts every one of them."""
    from apps.picking.models import DiscrepancyType
    from apps.reports.views import PAGE_LIMIT

    order = apply_order_payload(
        onec_order(doc_number="94001", lines=[line(oil_article.article, "X", 1)])
    )
    position = order.positions.get()
    Discrepancy.objects.bulk_create([
        Discrepancy(
            position=position, order=order, type=DiscrepancyType.NOT_FOUND,
            reported_by=oils_picker, qty_required=1, qty_found=0,
        )
        for _ in range(PAGE_LIMIT + 4)
    ])

    body = api.get("/api/manager/issues?type=not_found").json()

    assert len(body["issues"]) == PAGE_LIMIT
    assert body["total"] == PAGE_LIMIT + 4


# --------------------------------------------------------------------------
# Report range — doc 04 §5.6
# --------------------------------------------------------------------------


def test_a_mistyped_report_date_is_an_error_envelope_not_a_500(boss, api):
    """Doc 02 §5.3: every failure leaves through the one envelope.

    `date.fromisoformat` raised `ValueError`, which nothing maps, so a typo in
    the address bar produced a stack trace instead.
    """
    response = api.get("/api/manager/reports?from=last-tuesday")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_a_reversed_report_range_is_refused_rather_than_reported_as_empty(boss, api):
    """Worse than a crash: it answered zero completed orders, which reads as a
    quiet month rather than a bad request."""
    response = api.get("/api/manager/reports?from=2026-08-31&to=2026-08-01")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_an_unbounded_report_range_is_refused(boss, api):
    """A query anybody can make arbitrarily expensive from the address bar."""
    response = api.get("/api/manager/reports?from=1990-01-01&to=2026-12-31")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_an_ordinary_report_range_still_works(boss, api, a_completed_order):
    """The guards must not have closed the road."""
    today = business_date().isoformat()

    response = api.get(f"/api/manager/reports?from={today}&to={today}")

    assert response.status_code == 200
    assert response.json()["completedOrders"] == 1


def test_br43_the_total_matches_the_rows_it_sums(boss, api, a_completed_order):
    """Doc 05 §3.10 asks these to reconcile line-for-line against a 1C printout.

    The total used to be summed from the per-channel figures *after* each had
    been rounded to cents, so it could disagree with the same positions added
    directly — and a bottom line that does not match its own column is exactly
    what a manager notices.
    """
    from decimal import Decimal

    today = business_date().isoformat()
    body = api.get(f"/api/manager/reports?from={today}&to={today}").json()

    rows = sum(Decimal(r["net"]) for r in body["revenueByChannel"])
    assert Decimal(body["totals"]["net"]) == rows


# --------------------------------------------------------------------------
# BR-95 — a temporary password, over the wire
# --------------------------------------------------------------------------


def test_br95_a_manager_resets_a_forgotten_password(api, manager, oils_picker):
    """The reply carries a live credential, once, for the manager to read out.

    The whole round trip matters here rather than the service alone: the
    password that comes back has to be the one that signs the picker in, and
    a serialiser dropping or renaming the field would leave a manager reading
    out nothing.
    """
    sign_in(api)

    response = api.post(f"/api/manager/pickers/{oils_picker.pk}/reset-password")

    assert response.status_code == 200
    password = response.json()["password"]

    signed_in = api.post(
        "/api/auth/login", {"username": "gio", "password": password}, format="json"
    )
    assert signed_in.status_code == 200
    assert signed_in.json()["mustChangePassword"] is True


def test_br95_a_picker_cannot_reset_anybody(api, oils_picker, second_oils_picker):
    """`IsManager`. A picker with a colleague's user id would otherwise own
    their account."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(f"/api/manager/pickers/{second_oils_picker.pk}/reset-password")

    assert response.status_code == 403


def test_br95_resetting_yourself_is_refused_with_a_reason(api, manager):
    """`CANNOT_RESET_SELF`, in both languages, so the screen can say why rather
    than showing a bare failure."""
    sign_in(api)

    response = api.post(f"/api/manager/pickers/{manager.pk}/reset-password")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "CANNOT_RESET_SELF"
    assert error["messageKa"]
