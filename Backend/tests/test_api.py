"""API-level behaviour: guards, error codes, polling. Doc 04 §1, §6, §8, §9."""

import pytest

from apps.orders.models import PositionStatus
from tests.conftest import new_uuid

pytestmark = pytest.mark.django_db


def sign_in(api, username: str, password: str):
    return api.post(
        "/api/auth/login", {"username": username, "password": password}, format="json"
    )


# --------------------------------------------------------------------------
# Auth — doc 04 §1
# --------------------------------------------------------------------------


def test_login_returns_the_user_and_shift(api, oils_picker):
    response = sign_in(api, "gio", "picker-pass-1")

    assert response.status_code == 200
    body = response.json()
    assert body["user"]["fullName"] == "Giorgi K."
    assert body["user"]["role"] == "picker"
    assert body["user"]["team"] == "oils"
    assert body["shift"] is None


def test_login_with_a_wrong_password_returns_the_error_envelope(api, oils_picker):
    response = sign_in(api, "gio", "wrong")

    assert response.status_code == 401
    error = response.json()["error"]
    assert error["code"] == "INVALID_CREDENTIALS"
    # Both languages come from the server (doc 02 §5.3).
    assert error["message"]
    assert error["messageKa"]


def test_br86_a_deactivated_account_is_told_why(api, oils_picker, manager):
    from apps.accounts.services import update_account

    update_account(oils_picker, is_active=False, actor=manager)
    response = sign_in(api, "gio", "picker-pass-1")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DEACTIVATED"


def test_an_anonymous_request_is_not_authenticated(api):
    response = api.get("/api/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


# --------------------------------------------------------------------------
# Guards — doc 04 guard letters
# --------------------------------------------------------------------------


def test_br70_a_picker_sees_no_orders_until_clocked_in(api, oils_picker, order):
    sign_in(api, "gio", "picker-pass-1")

    response = api.get("/api/orders")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "NOT_CLOCKED_IN"


def test_br70_clocking_in_opens_the_order_list(api, oils_picker, order):
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")

    response = api.get("/api/orders")

    assert response.status_code == 200
    assert len(response.json()["orders"]) == 1


def test_br33_a_picker_cannot_reach_a_manager_route(api, oils_picker):
    sign_in(api, "gio", "picker-pass-1")

    response = api.get("/api/manager/dashboard")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_br33_the_stock_library_hides_prices_from_pickers(api, oils_picker, oil_article):
    sign_in(api, "gio", "picker-pass-1")

    response = api.get("/api/stock")

    item = response.json()["items"][0]
    assert "totalStock" in item
    # Stripped by the serialiser, never by the client.
    assert "unitPrice" not in item


def test_br33_a_manager_sees_prices(api, manager, oil_article):
    sign_in(api, "nino", "manager-pass-1")

    response = api.get("/api/stock")

    item = response.json()["items"][0]
    assert item["unitPrice"] == "150.0000"


def test_br22_available_is_total_minus_reserved(api, manager, oil_article, order):
    sign_in(api, "nino", "manager-pass-1")

    item = api.get("/api/stock").json()["items"][0]

    assert item["reservedStock"] == 12
    assert item["availableStock"] == item["totalStock"] - 12


def test_the_stock_library_says_how_much_it_is_not_showing(api, oils_picker, oil_article):
    """A picker searching a broad term saw fifty rows with nothing saying there
    were four hundred, and no way to know their product was one of the ones cut
    off. Both manager lists already send a `total` for exactly this reason."""
    from apps.catalog.models import Article, Department
    from apps.orders.views import STOCK_PAGE_SIZE

    Article.objects.bulk_create(
        [
            Article(
                key=f"MOBIL~BULK-{n}", brand="MOBIL", article=f"BULK-{n}",
                name="MOBIL - ზეთი", department=Department.OILS,
            )
            for n in range(STOCK_PAGE_SIZE + 5)
        ]
    )
    api.force_authenticate(oils_picker)

    body = api.get("/api/stock").json()

    assert len(body["items"]) == STOCK_PAGE_SIZE
    assert body["total"] == STOCK_PAGE_SIZE + 6


def test_br82_the_stock_library_answers_503_when_1c_cannot_be_reached(
    api, oils_picker, oil_article, monkeypatch
):
    """Doc 04 §4, §7.5. `RealOneCClient` raising this is already tested; what is
    tested here is that it reaches the picker as a `503` they can act on, rather
    than as a 500 that reads as the app being broken.
    """
    from apps.common.errors import WmsError
    from apps.orders import views

    class Unreachable:
        def get_stock(self, articles):
            raise WmsError("ONEC_UNAVAILABLE")

    monkeypatch.setattr(views, "get_onec_client", lambda: Unreachable())
    sign_in(api, "gio", "picker-pass-1")

    response = api.get("/api/stock")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ONEC_UNAVAILABLE"


def test_br82_1c_being_unreachable_leaves_the_picking_path_alone(
    api, oils_picker, order, position, monkeypatch
):
    """The claim doc 05 §2.10 makes on the picker's behalf: the stock library is
    the **only** screen that depends on 1C, so a picker can still work while it
    is down. Asserted rather than asserted-in-prose, because it is the reason
    BR-82 is an acceptable trade at all.
    """
    from apps.common.errors import WmsError
    from apps.orders import views

    class Unreachable:
        def get_stock(self, articles):
            raise WmsError("ONEC_UNAVAILABLE")

    monkeypatch.setattr(views, "get_onec_client", lambda: Unreachable())
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")

    assert api.get("/api/stock").status_code == 503
    assert api.get("/api/orders").status_code == 200
    assert api.post(f"/api/positions/{position.id}/claim").status_code == 200


# --------------------------------------------------------------------------
# Picking through the API — doc 04 §2
# --------------------------------------------------------------------------


def test_a_full_pick_through_the_api(api, oils_picker, order, position):
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")

    claim = api.post(f"/api/positions/{position.pk}/claim")
    assert claim.status_code == 200
    assert claim.json()["status"] == "pending"

    scan = api.post(
        f"/api/positions/{position.pk}/scan",
        {"barcode": "4620000000036", "clientUuid": new_uuid()},
        format="json",
    )
    assert scan.status_code == 200
    body = scan.json()
    assert body == {
        "accepted": True,
        "multiplier": 12,
        "qtyPicked": 12,
        "qtyRequired": 12,
        "positionStatus": "completed",
        "orderCompleted": True,
    }


def test_br40_over_quantity_names_the_excess_over_the_wire(
    api, oils_picker, order, position, oil_article
):
    from apps.catalog.models import Barcode

    Barcode.objects.create(barcode="4620000000043", article=oil_article, multiplier=20)
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")
    api.post(f"/api/positions/{position.pk}/claim")

    response = api.post(
        f"/api/positions/{position.pk}/scan",
        {"barcode": "4620000000043", "clientUuid": new_uuid()},
        format="json",
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "OVER_QUANTITY"
    assert error["details"]["excess"] == 8
    assert error["details"]["qtyRequired"] == 12


def test_br01_the_lock_banner_appears_within_one_poll_of_me(api, oils_picker, position):
    """`GET /me` carries `heldPosition`, so force-release reaches the phone in 3 s."""
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")
    api.post(f"/api/positions/{position.pk}/claim")

    held = api.get("/api/me").json()["heldPosition"]
    assert held["positionId"] == position.pk
    assert held["qtyRequired"] == 12

    from apps.picking.services import force_release

    force_release(position.pk, actor=oils_picker)

    assert api.get("/api/me").json()["heldPosition"] is None


def test_br47_the_default_view_lists_only_this_teams_positions(
    api, parts_picker, order, position
):
    """BR-47: a picker sees their team's positions, and a count of the rest.

    Raised by the user. The order *list* had always filtered by team while the
    order *detail* showed every row, so a picker opened an order and found
    another department's items in it — visible, unclaimable, and nothing they
    had asked to see. The count is what keeps BR-48 legible: the order is not
    ready to leave just because their own share is done.
    """
    sign_in(api, "marco", "picker-pass-3")
    api.post("/api/shifts/clock-in")

    team_view = api.get(f"/api/orders/{order.pk}").json()

    # The fixture's only position is an oils one, and this is a parts picker.
    assert team_view["positions"] == []
    assert team_view["otherDepartmentItems"] == 1


def test_br55_the_all_items_view_shows_everything_and_marks_it_unclaimable(
    api, parts_picker, order, position
):
    """BR-55: view other departments, never claim there."""
    sign_in(api, "marco", "picker-pass-3")
    api.post("/api/shifts/clock-in")

    all_view = api.get(f"/api/orders/{order.pk}?view=all").json()

    assert all_view["positions"][0]["claimable"] is False
    # Visible, with its holder named (BR-01), and nothing is hidden here — the
    # count belongs to the default view.
    assert all_view["positions"][0]["itemName"]
    assert all_view["otherDepartmentItems"] == 0


def test_br61_a_position_without_barcodes_is_marked_in_the_payload(
    api, oils_picker, order
):
    from apps.catalog.models import Article, Department
    from apps.orders.models import Position

    bare = Article.objects.create(
        article="NEW-1", name="ახალი", department=Department.OILS
    )
    Position.objects.create(
        order=order, article=bare, line_name=bare.name,
        department=Department.OILS, qty_required=1,
    )
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")

    rows = api.get(f"/api/orders/{order.pk}").json()["positions"]
    gap = next(row for row in rows if row["article"] == "NEW-1")

    assert gap["hasBarcodes"] is False
    assert gap["claimable"] is False


def test_br38_pickers_see_the_customer_name_never_the_code(api, oils_picker, order):
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")

    card = api.get("/api/orders").json()["orders"][0]

    assert card["customerName"] == "ირაკლი შანიძე"
    assert "customerCode" not in card
    assert card["driverName"] == "ლაშა ტესტაძე"


def test_br41_the_order_comment_is_carried_but_never_parsed(api, oils_picker, order):
    order.order_comment = "/ფასი 750/"
    order.save(update_fields=["order_comment"])
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")

    card = api.get("/api/orders").json()["orders"][0]

    assert card["comment"] == "/ფასი 750/"
    # Nothing was derived from it: the price fields are untouched by the comment.
    assert "price" not in card


# --------------------------------------------------------------------------
# Polling — doc 04 §6
# --------------------------------------------------------------------------


def test_polled_endpoints_answer_304_when_nothing_changed(api, oils_picker, order):
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")

    first = api.get("/api/orders")
    assert first.status_code == 200
    tag = first["ETag"]
    assert tag

    second = api.get("/api/orders", headers={"If-None-Match": tag})
    assert second.status_code == 304
    assert not second.content


def test_the_etag_changes_when_the_payload_does(api, oils_picker, order, position):
    """The order detail carries position status, so a claim must invalidate it.

    The list card does not: it reports counts, and a claim moves none of them.
    """
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")
    tag = api.get(f"/api/orders/{order.pk}")["ETag"]

    api.post(f"/api/positions/{position.pk}/claim")

    assert api.get(f"/api/orders/{order.pk}")["ETag"] != tag


def test_me_supports_conditional_requests(api, oils_picker):
    sign_in(api, "gio", "picker-pass-1")
    first = api.get("/api/me")
    assert api.get("/api/me", headers={"If-None-Match": first["ETag"]}).status_code == 304


# --------------------------------------------------------------------------
# Manager routes — doc 04 §5
# --------------------------------------------------------------------------


def test_br67_a_manager_creates_a_picker(api, manager):
    sign_in(api, "nino", "manager-pass-1")

    response = api.post(
        "/api/manager/pickers",
        {
            "username": "newpicker",
            "password": "a-good-password-1",
            "fullName": "ახალი მკრეფავი",
            "role": "picker",
            "team": "oils",
        },
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["team"] == "oils"


def test_br86_there_is_no_delete_endpoint_for_an_account(api, manager, oils_picker):
    sign_in(api, "nino", "manager-pass-1")
    response = api.delete(f"/api/manager/pickers/{oils_picker.pk}")
    assert response.status_code == 405


def test_br16_forwarding_without_a_comment_is_refused_over_the_wire(
    api, manager, oils_picker, position
):
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, report_not_found

    clock_in(oils_picker)
    claim_position(oils_picker, position.pk)
    issue = report_not_found(oils_picker, position.pk)["issueId"]

    sign_in(api, "nino", "manager-pass-1")
    response = api.post(f"/api/manager/issues/{issue}/forward", {"comment": ""}, format="json")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "COMMENT_REQUIRED"


def test_br06_a_manager_force_releases_a_position(api, manager, oils_picker, position):
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position

    clock_in(oils_picker)
    claim_position(oils_picker, position.pk)

    sign_in(api, "nino", "manager-pass-1")
    response = api.post(f"/api/manager/positions/{position.pk}/force-release")

    assert response.status_code == 200
    position.refresh_from_db()
    assert position.status == PositionStatus.VACANT


# --------------------------------------------------------------------------
# Health — doc 04 §9
# --------------------------------------------------------------------------


def test_health_probes_a_database_write(api):
    response = api.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert "outboxDepth" in body
    assert "oldestUndeliveredAt" in body
    assert "lastOneCContactAt" in body


def test_health_does_not_take_the_write_lock_on_every_request(api):
    """Doc 02 §11 asks for a write probe, not a write per request.

    This endpoint is unauthenticated by design — doc 04 §9 specifies it, Caddy
    does not restrict it, `deploy/README.md` curls it — so a write on every hit
    let anybody who could reach the host take SQLite's single exclusive write
    lock as often as they liked. That lock is the resource doc 02 §3.1's whole
    concurrency argument rests on: every claim and every scan queues behind it.
    """
    from apps.common.models import HealthProbe

    assert api.get("/api/health").json()["database"] == "ok"
    first = HealthProbe.objects.get(singleton=1).at

    for _ in range(5):
        assert api.get("/api/health").json()["database"] == "ok"

    assert HealthProbe.objects.get(singleton=1).at == first, (
        "inside the interval the standing probe answers; nothing is written"
    )


def test_health_writes_again_once_the_interval_has_passed(api, settings):
    """The debounce must not turn the probe off: a read-only disk has to be
    caught within one interval."""
    from datetime import timedelta

    from apps.common.models import HealthProbe
    from apps.common.timeutils import now
    from config.health import PROBE_INTERVAL_SECONDS

    api.get("/api/health")
    stale = now() - timedelta(seconds=PROBE_INTERVAL_SECONDS + 1)
    HealthProbe.objects.filter(singleton=1).update(at=stale)

    api.get("/api/health")

    assert HealthProbe.objects.get(singleton=1).at > stale, "the disk is probed again"


def test_the_openapi_schema_generates(api, manager):
    """Doc 02 §3.4: this is what keeps the frontend's types honest."""
    sign_in(api, "nino", "manager-pass-1")
    response = api.get("/api/schema?format=json")
    assert response.status_code == 200


# --------------------------------------------------------------------------
# Picker endpoints that had no HTTP-level test — doc 04 §2, §3
#
# Their services were covered, but the view layer is where `IsClockedIn` and
# the response shapes live, and doc 02 §10 asks for exactly that: "Auth,
# permission classes, IsClockedIn, every error code".
# --------------------------------------------------------------------------


def test_br06_a_picker_releases_a_position_over_the_wire(api, oils_picker, position):
    """BR-06: only a person unlocks a position — it never times out on its own."""
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")
    api.post(f"/api/positions/{position.pk}/claim")

    response = api.post(f"/api/positions/{position.pk}/release")

    assert response.status_code == 200
    assert response.json() == {"positionId": position.pk, "status": "vacant"}
    # The lock banner clears within one poll.
    assert api.get("/api/me").json()["heldPosition"] is None


def test_release_requires_a_clocked_in_picker(api, oils_picker, position):
    """BR-70 guards every picker action, release included."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(f"/api/positions/{position.pk}/release")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "NOT_CLOCKED_IN"


def test_br75_reporting_not_found_over_the_wire_names_what_to_reshelve(
    api, oils_picker, position
):
    """BR-75: the response carries the number of units to put back, in both
    languages, because only the server knows the count."""
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")
    api.post(f"/api/positions/{position.pk}/claim")
    api.post(
        f"/api/positions/{position.pk}/scan",
        {"barcode": "4620000000012", "clientUuid": new_uuid()},
        format="json",
    )

    response = api.post(f"/api/positions/{position.pk}/not-found", {}, format="json")

    assert response.status_code == 200
    body = response.json()
    assert body["positionStatus"] == "blocked_not_found"
    assert body["scansVoided"] == 1
    assert body["pickerReleased"] is True
    assert body["message"], "the picker must be told how many units to re-shelve"

    position.refresh_from_db()
    assert position.qty_picked == 0


def test_reporting_insufficient_quantity_over_the_wire(api, oils_picker, position):
    """BR-18: the picker states how many were actually on the shelf."""
    sign_in(api, "gio", "picker-pass-1")
    api.post("/api/shifts/clock-in")
    api.post(f"/api/positions/{position.pk}/claim")

    response = api.post(
        f"/api/positions/{position.pk}/insufficient", {"qtyFound": 3}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["positionStatus"] == "blocked_short"


def test_br19_any_picker_may_take_a_return_to_shelf_task(
    api, oils_picker, parts_picker, order, position
):
    """BR-19, BR-49: return-to-shelf tasks ignore team routing entirely.

    The goods have to go back regardless of which aisle they came from, so an
    oils task is claimable by a parts picker.
    """
    from apps.picking.models import ReturnReason, ReturnToShelfTask

    task = ReturnToShelfTask.objects.create(
        order=order, position=position, article=position.article,
        qty=2, reason=ReturnReason.QTY_REDUCED,
    )

    # A parts picker, on the other team from this oils position.
    sign_in(api, "marco", "picker-pass-3")
    api.post("/api/shifts/clock-in")

    listing = api.get("/api/return-to-shelf")
    assert listing.status_code == 200
    ids = [t["id"] for t in listing.json()["tasks"]]
    assert task.pk in ids, "BR-19: the task must be visible to either team"

    done = api.post(f"/api/return-to-shelf/{task.pk}/complete")
    assert done.status_code == 200
    assert done.json() == {"id": task.pk, "status": "done"}


# --------------------------------------------------------------------------
# Unknown ids must be rejected, never crash — found by fuzzing the API
# --------------------------------------------------------------------------
#
# A bare `Model.objects.get()` on an id the client invented raises
# `DoesNotExist`, which DRF does not handle: it escaped as a 500 and, under
# DEBUG, as a stack trace naming the model. These assert the clean rejection at
# each place a client-supplied article id reaches the database.


def test_a_good_return_for_an_unknown_article_is_rejected_not_a_crash(api, clocked_in):
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        "/api/returns/good", {"article": "NO-SUCH-ARTICLE", "qty": 1}, format="json"
    )

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["details"]["article"] == "NO-SUCH-ARTICLE"
    assert error["messageKa"]


def test_a_flawed_report_for_an_unknown_article_is_rejected_not_a_crash(api, clocked_in):
    import io

    from PIL import Image

    sign_in(api, "gio", "picker-pass-1")
    buffer = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buffer, format="JPEG")
    buffer.seek(0)
    # A real multipart upload always carries a filename, and the serializer now
    # says so. Without one this fails on the file rather than on the article,
    # which is not what this test is about.
    buffer.name = "IMG_0001.jpg"

    response = api.post(
        "/api/returns/flawed",
        {"article": "NO-SUCH-ARTICLE", "qty": 1, "reason": "დაზიანება", "photo": buffer},
        format="multipart",
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_setting_the_department_of_an_unknown_article_is_rejected_not_a_crash(api, manager):
    sign_in(api, "nino", "manager-pass-1")

    response = api.patch(
        "/api/manager/articles/NO-SUCH-ARTICLE", {"department": "oils"}, format="json"
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_an_unhandled_does_not_exist_degrades_to_404_rather_than_500(api, manager):
    """The net beneath the services.

    Services should raise `WmsError` themselves, but a future bare `.get()`
    must not be able to crash an endpoint and leak a stack trace.
    """
    from django.core.exceptions import ObjectDoesNotExist

    from apps.common.errors import exception_handler

    response = exception_handler(ObjectDoesNotExist("Article matching query"), {})

    assert response.status_code == 404
    assert response.data["error"]["code"] == "NOT_FOUND"


def test_a_picker_reads_their_own_monthly_activity(api, oils_picker, clocked_in):
    """BR-51 over months. Its own endpoint rather than part of `/me`, which
    every phone polls every three seconds — this is a year of history that
    changes at most once a day."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.get("/api/me/activity?months=3")

    assert response.status_code == 200
    months = response.json()["months"]
    assert len(months) == 3
    assert set(months[0]) == {"month", "completed"}


def test_the_month_count_is_clamped_rather_than_refused(api, oils_picker, clocked_in):
    """A number from the address bar must not become an arbitrarily expensive
    query, and a client asking for a thousand months is not worth an error."""
    sign_in(api, "gio", "picker-pass-1")

    assert len(api.get("/api/me/activity?months=9999").json()["months"]) == 36
    assert len(api.get("/api/me/activity?months=0").json()["months"]) == 1
    assert len(api.get("/api/me/activity?months=nonsense").json()["months"]) == 12
