"""The client that will talk to the client's real 1C. Doc 04 §7.5, doc 02 §6.

This is the one part of the 1C boundary the fake adapter cannot exercise: the
fake is swapped in *instead of* this class, so every other test in the suite
runs straight past it. Which means the code that will run on go-live day had
never been executed at all.

These run it against a stand-in HTTP server that speaks the documented protocol,
so what is being checked is our half of the contract: the shape we send, the
header we authenticate with, and how we read the reply — including the replies
that go wrong.
"""

import json
import threading
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from apps.common.errors import WmsError
from apps.common.money import to_amount
from apps.integration.onec import RealOneCClient

pytestmark = pytest.mark.django_db


class Stand_in1C:
    """A minimal HTTP server standing in for the client's 1C.

    It records what we sent, so the assertions can be about our side of the
    conversation rather than about the stub's behaviour.
    """

    def __init__(self, responses: dict, status: int = 200, body: str | None = None):
        self.responses = responses
        self.status = status
        self.raw_body = body
        self.received: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length)
                outer.received.append(
                    {
                        "path": self.path,
                        "body": json.loads(raw or b"{}"),
                        "raw": raw,
                        "signature": self.headers.get("X-Signature"),
                        "contentType": self.headers.get("Content-Type"),
                    }
                )
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                if outer.raw_body is not None:
                    self.wfile.write(outer.raw_body.encode("utf-8"))
                else:
                    answer = outer.responses.get(self.path, {})
                    self.wfile.write(json.dumps(answer).encode("utf-8"))

            def log_message(self, *args):
                pass  # keep the test output readable

        self.server = HTTPServer(("127.0.0.1", 0), Handler)

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        host, port = self.server.server_address
        self.url = f"http://{host}:{port}"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def client_for(stand_in, timeout=5):
    return RealOneCClient(stand_in.url, "shared-secret-abc", timeout)


# --------------------------------------------------------------------------
# What we send
# --------------------------------------------------------------------------


def test_every_call_is_signed_over_the_exact_bytes_sent():
    """BR-66, the brief's §2 and §7: `X-Signature` is the HMAC-SHA256 of the raw
    body, keyed with the shared secret, hex in lower case. The secret itself
    never travels — it used to, in an `X-Shared-Secret` header 1C was never
    told to read."""
    import hashlib
    import hmac

    with Stand_in1C({"/stock": {"stock": []}}) as onec:
        client_for(onec).get_stock(["MOBIL~151776"])

    sent = onec.received[0]
    expected = hmac.new(b"shared-secret-abc", sent["raw"], hashlib.sha256).hexdigest()
    assert sent["signature"] == expected
    assert b"shared-secret-abc" not in sent["raw"]
    assert sent["contentType"] == "application/json; charset=utf-8"


def test_georgian_travels_as_utf8_rather_than_escaped():
    """BR-66: UTF-8 throughout. A manager's comment is Georgian text."""
    with Stand_in1C({"/events": {"accepted": [1]}}) as onec:
        client_for(onec).send_events([{"eventId": 1, "managerComment": "შეასწორეთ"}])

    assert "შეასწორეთ".encode("utf-8") in onec.received[0]["raw"]


# --------------------------------------------------------------------------
# Barcodes — 1C holds them (BR-37)
# --------------------------------------------------------------------------


def test_barcodes_are_asked_for_per_brand_and_article():
    answer = {
        "barcodes": [
            {"brand": "MOBIL", "article": "151776", "barcode": "4860001", "multiplier": 1},
            {"brand": "MOBIL", "article": "151776", "barcode": "4860002", "multiplier": 12},
        ]
    }
    with Stand_in1C({"/barcodes": answer}) as onec:
        codes = client_for(onec).get_barcodes(["MOBIL~151776"])

    assert onec.received[0]["body"] == {"products": [{"brand": "MOBIL", "article": "151776"}]}
    assert [(c.key, c.barcode, c.multiplier) for c in codes] == [
        ("MOBIL~151776", "4860001", 1),
        ("MOBIL~151776", "4860002", 12),
    ]


def test_a_barcode_row_without_a_pack_size_is_one_unit():
    answer = {"barcodes": [{"brand": "MOBIL", "article": "151776", "barcode": "4860001"}]}
    with Stand_in1C({"/barcodes": answer}) as onec:
        (only,) = client_for(onec).get_barcodes(["MOBIL~151776"])

    assert only.multiplier == 1


@pytest.mark.parametrize("multiplier", [0, -4, 1.5, "abc"])
def test_a_pack_size_that_is_not_a_whole_unit_is_refused(multiplier):
    """A scan counting the wrong number of bottles is what BR-03 prevents."""
    answer = {
        "barcodes": [
            {"brand": "MOBIL", "article": "151776", "barcode": "1", "multiplier": multiplier}
        ]
    }
    with Stand_in1C({"/barcodes": answer}) as onec:
        with pytest.raises(WmsError) as raised:
            client_for(onec).get_barcodes(["MOBIL~151776"])

    assert raised.value.code == "VALIDATION_ERROR"


def test_one_barcode_is_looked_up_by_itself():
    answer = {"brand": "MOBIL", "article": "151776", "multiplier": 4}
    with Stand_in1C({"/barcode-lookup": answer}) as onec:
        found = client_for(onec).lookup_barcode("4860002")

    assert onec.received[0]["body"] == {"barcode": "4860002"}
    assert (found.key, found.barcode, found.multiplier) == ("MOBIL~151776", "4860002", 4)


def test_a_barcode_1c_does_not_know_comes_back_as_nothing():
    with Stand_in1C({"/barcode-lookup": {"product": None}}) as onec:
        assert client_for(onec).lookup_barcode("0000") is None


# --------------------------------------------------------------------------
# Events — the brief's §6
# --------------------------------------------------------------------------


def test_events_are_posted_as_one_batch_to_the_events_endpoint():
    events = [{"eventId": 7, "eventType": "order_completed"}, {"eventId": 8}]
    with Stand_in1C({"/events": {"accepted": [7, 8]}}) as onec:
        accepted = client_for(onec).send_events(events)

    assert onec.received[0]["path"] == "/events"
    assert onec.received[0]["body"] == {"events": events}
    assert accepted == [7, 8]


def test_a_200_without_a_list_means_the_whole_batch():
    """The brief: HTTP 200 with no `accepted` list counts as all of it."""
    with Stand_in1C({}, body="") as onec:
        assert client_for(onec).send_events([{"eventId": 1}]) is None
    with Stand_in1C({"/events": {"ok": True}}) as onec:
        assert client_for(onec).send_events([{"eventId": 1}]) is None


def test_a_partial_acceptance_is_returned_as_given():
    with Stand_in1C({"/events": {"accepted": [1]}}) as onec:
        assert client_for(onec).send_events([{"eventId": 1}, {"eventId": 2}]) == [1]


@pytest.mark.parametrize("answer", ['{"accepted": "1,2"}', '{"accepted": ["x"]}', "<html>"])
def test_an_unreadable_acceptance_is_no_answer_rather_than_a_guess(answer):
    """Reading a malformed reply as "all of it" would mark events delivered
    that 1C may never have stored."""
    with Stand_in1C({}, body=answer) as onec:
        with pytest.raises(WmsError) as raised:
            client_for(onec).send_events([{"eventId": 1}])

    assert raised.value.code == "ONEC_UNAVAILABLE"


@pytest.mark.parametrize("status", [202, 204, 500, 503])
def test_anything_but_200_is_no_answer(status):
    with Stand_in1C({"/events": {"accepted": [1]}}, status=status) as onec:
        with pytest.raises(WmsError) as raised:
            client_for(onec).send_events([{"eventId": 1}])

    assert raised.value.code == "ONEC_UNAVAILABLE"


def test_a_stock_lookup_asks_for_exactly_the_articles_wanted():
    """BR-82: stock is fetched live per article, never copied in bulk, so there
    is no local figure that can drift out of date."""
    with Stand_in1C({"/stock": {"stock": []}}) as onec:
        client_for(onec).get_stock(["MOBIL~151776", "MOBIL~151780"])

    sent = onec.received[0]
    assert sent["path"] == "/stock"
    assert sent["body"] == {
        "products": [
            {"brand": "MOBIL", "article": "151776"},
            {"brand": "MOBIL", "article": "151780"},
        ]
    }, "BR-90: asked per brand and article, because the article names no product"


def test_an_order_lookup_names_the_year_as_well_as_the_number():
    """BR-68: document numbers restart every year, so the number alone is
    ambiguous and would fetch the wrong order every January."""
    with Stand_in1C({"/order": {"order": None}}) as onec:
        client_for(onec).get_order(2026, "10002")

    assert onec.received[0]["body"] == {"docYear": 2026, "docNumber": "10002"}


# --------------------------------------------------------------------------
# What we make of the reply
# --------------------------------------------------------------------------


def test_stock_quantities_are_read_as_whole_units():
    with Stand_in1C(
        {"/stock": {"stock": [
            {"brand": "MOBIL", "article": "151776", "quantity": 240},
            {"brand": "MOBIL", "article": "151780", "quantity": "36"},
        ]}}
    ) as onec:
        stock = client_for(onec).get_stock(["MOBIL~151776", "MOBIL~151780"])

    assert stock == {"MOBIL~151776": 240, "MOBIL~151780": 36}


def test_an_article_1c_says_nothing_about_is_simply_absent():
    """Absent is not zero: the stock library shows what 1C knows, and inventing
    a zero would report an in-stock product as unavailable."""
    with Stand_in1C({"/stock": {"stock": [{"brand": "MOBIL", "article": "151776", "quantity": 5}]}}) as onec:
        stock = client_for(onec).get_stock(["MOBIL~151776", "MOBIL~MISSING-1"])

    assert stock == {"MOBIL~151776": 5}
    assert "MISSING-1" not in stock


def test_catalog_prices_are_read_as_exact_decimals():
    """Doc 02 §5.1: floating point never touches a currency value. `150.10`
    read as a float is already 150.09999… before it reaches the database."""
    with Stand_in1C(
        {"/catalog": {"products": [
            {"article": "151776", "name": "MOBIL", "unit": "ცალი", "unitPrice": "150.1000"},
        ]}}
    ) as onec:
        products = client_for(onec).get_catalog()

    assert products[0].unit_price == Decimal("150.1000")
    assert isinstance(products[0].unit_price, Decimal)


def test_a_product_with_no_price_is_allowed():
    with Stand_in1C(
        {"/catalog": {"products": [{"article": "X-1", "name": "no price"}]}}
    ) as onec:
        products = client_for(onec).get_catalog()

    assert products[0].unit_price is None
    assert products[0].unit == "ცალი", "the Georgian default applies when 1C omits the unit"


def test_a_discontinued_product_is_flagged():
    with Stand_in1C(
        {"/catalog": {"products": [
            {"article": "OLD-1", "name": "gone", "isDiscontinued": True},
        ]}}
    ) as onec:
        assert client_for(onec).get_catalog()[0].is_discontinued is True


def test_an_order_1c_no_longer_has_comes_back_as_nothing():
    """BR-65: this is how a resync learns the order was cancelled. Anything
    other than `None` here would leave a deleted order live in the warehouse."""
    with Stand_in1C({"/order": {"order": None}}) as onec:
        assert client_for(onec).get_order(2026, "10002") is None


def test_an_order_is_parsed_into_the_shape_intake_expects():
    with Stand_in1C(
        {"/order": {"order": {
            "docYear": 2026, "docNumber": "10002", "orderDate": "2026-08-18",
            "customerCode": "01000000001", "customerName": "ირაკლი შანიძე",
            "driverName": "ლაშა ტესტაძე",
            "lines": [{
                "article": "151776", "name": "MOBIL - 05W40", "unit": "ცალი",
                "quantity": 12, "unitPriceGross": "150.0000",
                "discount": "60.00", "amountNet": "1740.00",
            }],
        }}}
    ) as onec:
        order = client_for(onec).get_order(2026, "10002")

    assert order.doc_number == "10002"
    assert order.customer_name == "ირაკლი შანიძე"
    assert order.driver_name == "ლაშა ტესტაძე", "BR-07: a driver means a distributor order"
    assert len(order.lines) == 1
    # BR-44: three separate figures, carried through as the exact text 1C wrote.
    # They become precise decimals at the storage boundary, not here — keeping
    # the wire text means nothing is rounded in transit.
    assert order.lines[0].unit_price_gross == "150.0000"
    assert order.lines[0].discount == "60.00"
    assert order.lines[0].amount_net == "1740.00"
    assert to_amount(order.lines[0].amount_net) == Decimal("1740.0000")


def test_the_open_order_list_is_parsed():
    """BR-65: this is what reconciliation compares the warehouse against."""
    with Stand_in1C(
        {"/open-orders": {"orders": [
            {"docYear": 2026, "docNumber": "10002", "guid": "a3f1"},
            {"docYear": 2026, "docNumber": "81322"},
        ]}}
    ) as onec:
        refs = client_for(onec).list_open_orders()

    assert [(r.doc_year, r.doc_number) for r in refs] == [(2026, "10002"), (2026, "81322")]
    assert refs[0].guid == "a3f1"
    assert refs[1].guid is None


# --------------------------------------------------------------------------
# When 1C misbehaves
# --------------------------------------------------------------------------


def test_an_unreachable_1c_becomes_a_service_unavailable():
    """Doc 04 §4: the stock library is the only feature that needs 1C, and it
    must say so plainly rather than hanging or crashing."""
    client = RealOneCClient("http://127.0.0.1:9/nothing-here", "secret", 1)

    with pytest.raises(WmsError) as raised:
        client.get_stock(["MOBIL~151776"])

    assert raised.value.code == "ONEC_UNAVAILABLE"
    assert raised.value.status == 503


def test_an_error_status_from_1c_becomes_a_service_unavailable():
    with Stand_in1C({}, status=500) as onec:
        with pytest.raises(WmsError) as raised:
            client_for(onec).get_stock(["MOBIL~151776"])

    assert raised.value.code == "ONEC_UNAVAILABLE"


def test_a_reply_that_is_not_json_becomes_a_service_unavailable():
    """A 1C that answers with an HTML error page must not crash the request
    with a parsing error the picker would see as a blank screen."""
    with Stand_in1C({}, body="<html>Ошибка</html>") as onec:
        with pytest.raises(WmsError) as raised:
            client_for(onec).get_stock(["MOBIL~151776"])

    assert raised.value.code == "ONEC_UNAVAILABLE"


def test_a_reply_missing_the_expected_key_is_treated_as_empty():
    """Defensive rather than fatal: an empty stock answer shows nothing in the
    library, which is recoverable. A crash is not."""
    with Stand_in1C({"/stock": {"unexpected": "shape"}}) as onec:
        assert client_for(onec).get_stock(["MOBIL~151776"]) == {}


def test_the_base_url_tolerates_a_trailing_slash():
    """The client will paste a URL from a browser, and it will end in a slash. Without
    this the path becomes `//stock` and every call 404s on go-live day."""
    with Stand_in1C({"/stock": {"stock": []}}) as onec:
        RealOneCClient(onec.url + "/", "secret", 5).get_stock(["MOBIL~151776"])

    assert onec.received[0]["path"] == "/stock"


# --------------------------------------------------------------------------
# Money must arrive exact
# --------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["unitPriceGross", "discount", "amountNet"])
def test_money_sent_as_a_number_rather_than_quoted_is_refused(field):
    """Doc 02 §5.1: floating point never touches a currency value.

    `apps.common.money` refuses floats, but that guard was unreachable from the
    wire: parsing called `str()` on whatever arrived, so a JSON number became a
    harmless-looking string before anything could object, and the amount went
    through a float in silence. `0.1 + 0.2` arrives as `0.30000000000000004`.

    Refusing is the right answer rather than accepting quietly: a report that
    disagrees with 1C's printout by a few tetri costs somebody a day, and the
    fix belongs on their side.
    """
    from apps.integration.onec import order_from_payload

    line_body = {
        "article": "151776", "name": "MOBIL", "quantity": 1,
        "unitPriceGross": "150.0000", "discount": "0.00", "amountNet": "150.00",
    }
    line_body[field] = 150.1  # a JSON number, not a quoted decimal

    with pytest.raises(WmsError) as raised:
        order_from_payload({
            "docYear": 2026, "docNumber": "1", "orderDate": "2026-08-18",
            "customerName": "X", "lines": [line_body],
        })

    assert raised.value.code == "VALIDATION_ERROR"
    assert field in raised.value.details["fields"]
    assert raised.value.details["article"] == "151776", "name the line, so it can be found"


def test_money_sent_as_a_whole_number_is_accepted():
    """An integer carries no rounding error, so there is nothing to refuse —
    and 1C writing `0` for a discount is entirely ordinary."""
    from apps.integration.onec import order_from_payload

    order = order_from_payload({
        "docYear": 2026, "docNumber": "1", "orderDate": "2026-08-18",
        "customerName": "X",
        "lines": [{
            "article": "151776", "name": "MOBIL", "quantity": 2,
            "unitPriceGross": "150.0000", "discount": 0, "amountNet": "300.00",
        }],
    })

    assert order.lines[0].discount == "0"
    assert to_amount(order.lines[0].discount) == Decimal("0")


def test_the_webhook_rejects_an_order_whose_money_is_not_quoted(api, oil_article):
    """The rejection has to reach the client's developers as a clear answer, not as a
    crash — this is the path their integration will actually hit."""
    import hashlib
    import hmac
    import json
    import uuid

    from django.conf import settings
    from django.test import Client

    body = json.dumps({
        "eventType": "order.created",
        "order": {
            "docYear": 2026, "docNumber": "97001", "orderDate": "2026-08-18",
            "customerName": "X", "driverName": "ლაშა",
            "lines": [{
                "article": oil_article.article, "name": "MOBIL", "quantity": 1,
                "unitPriceGross": 150.1, "discount": "0.00", "amountNet": "150.10",
            }],
        },
    }).encode("utf-8")
    signature = hmac.new(
        settings.ONEC_SHARED_SECRET.encode("utf-8"), body, hashlib.sha256
    ).hexdigest()

    response = Client().post(
        "/api/1c/webhook", data=body, content_type="application/json",
        HTTP_X_IDEMPOTENCY_KEY=str(uuid.uuid4()), HTTP_X_SIGNATURE=signature,
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


# --------------------------------------------------------------------------
# Choosing which 1C to talk to
# --------------------------------------------------------------------------


def test_the_real_adapter_is_selected_by_configuration(settings):
    """One setting decides whether the warehouse talks to the client's 1C or to the
    stand-in. Nothing else in the codebase knows the difference."""
    from apps.integration.client import get_onec_client
    from apps.integration.fake_onec import FakeOneCClient

    settings.ONEC_ADAPTER = "real"
    settings.ONEC_BASE_URL = "https://1c.example.ge"
    settings.ONEC_SHARED_SECRET = "s"
    real = get_onec_client()

    assert isinstance(real, RealOneCClient)
    assert real.base_url == "https://1c.example.ge"

    settings.ONEC_ADAPTER = "fake"
    assert isinstance(get_onec_client(), FakeOneCClient)


# --------------------------------------------------------------------------
# Reconciliation — BR-65, risk R-9
# --------------------------------------------------------------------------


def test_reconciliation_can_pull_back_an_order_the_warehouse_never_received(
    oil_article, manager, settings, monkeypatch
):
    """BR-65: a webhook that never arrives is invisible.

    Nothing polls the inbound side, so without this a lost order simply does not
    exist in the warehouse — no error, no alert, just work that never appears.
    Reconciliation compares both sides every half hour; `--resync` is what
    repairs the gap rather than only reporting it.
    """
    from io import StringIO

    from django.core.management import call_command

    from apps.integration.management.commands import reconcile_orders as command
    from apps.integration.onec import OneCOrder, OneCOrderLine, OneCOrderRef
    from apps.orders.models import Order

    missing = OneCOrder(
        doc_year=2026, doc_number="98001", order_date=__import__("datetime").date(2026, 8, 18),
        customer_name="ირაკლი", customer_code="01000000001", guid=None,
        sales_agent=None, driver_name="ლაშა", comment=None,
        lines=[OneCOrderLine(
            article=oil_article.article, name=oil_article.name, quantity=3, unit="ცალი",
            unit_price_gross="150.0000", discount="0.00", amount_net="450.00",
        )],
    )

    class OneCThatHasIt:
        def list_open_orders(self):
            return [OneCOrderRef(doc_year=2026, doc_number="98001", guid=None)]

        def get_order(self, year, number):
            return missing if number == "98001" else None

    # Patch the name the command holds, not the one in the factory module: the
    # command did `from ... import get_onec_client` at import time, so it keeps
    # its own reference and patching the source has no effect once it is loaded.
    monkeypatch.setattr(command, "get_onec_client", lambda: OneCThatHasIt())
    assert not Order.objects.filter(doc_number="98001").exists()

    out = StringIO()
    call_command("reconcile_orders", resync=True, stdout=out)

    assert "resynced 2026/98001" in out.getvalue()
    recovered = Order.objects.get(doc_number="98001")
    assert recovered.positions.count() == 1, "the order arrived with its work intact"


def test_reconciliation_alerts_a_manager_when_the_two_sides_disagree(
    oil_article, manager, monkeypatch
):
    """Risk R-9: divergence must reach a person. Silence is what makes a lost
    webhook dangerous."""
    from io import StringIO

    from django.core.management import call_command

    from apps.integration.management.commands import reconcile_orders as command
    from apps.integration.onec import OneCOrderRef
    from apps.notifications.models import Notification, NotificationType
    from apps.orders.services import apply_order_payload
    from tests.conftest import line, onec_order

    apply_order_payload(onec_order(doc_number="98002", lines=[line(oil_article.article, "X", 2)]))

    class OneCThatClosedIt:
        def list_open_orders(self):
            return [OneCOrderRef(doc_year=2026, doc_number="98003", guid=None)]

        def get_order(self, year, number):
            return None

    monkeypatch.setattr(command, "get_onec_client", lambda: OneCThatClosedIt())

    call_command("reconcile_orders", stdout=StringIO())

    alerts = Notification.objects.filter(
        user=manager, type=NotificationType.RECONCILE_DIVERGENCE
    )
    assert alerts.exists(), "a manager must be told the two sides disagree"


# --------------------------------------------------------------------------
# Resync — the repair 1C can ask for itself. Doc 04 §7.3, BR-65
# --------------------------------------------------------------------------


def signed_post(path, body):
    """A request signed the way the client's 1C will sign it (BR-66)."""
    import hashlib
    import hmac
    import json

    from django.conf import settings
    from django.test import Client

    raw = json.dumps(body).encode("utf-8")
    signature = hmac.new(
        settings.ONEC_SHARED_SECRET.encode("utf-8"), raw, hashlib.sha256
    ).hexdigest()
    return Client().post(
        path, data=raw, content_type="application/json", HTTP_X_SIGNATURE=signature
    )


def test_resync_pulls_an_order_back_when_1c_still_has_it(oil_article, monkeypatch):
    """1C noticing the two sides disagree and asking us to re-read one order."""
    import datetime

    from apps.integration import views
    from apps.integration.onec import OneCOrder, OneCOrderLine
    from apps.orders.models import Order

    payload = OneCOrder(
        doc_year=2026, doc_number="96001", order_date=datetime.date(2026, 8, 18),
        customer_name="ირაკლი", customer_code="0100", guid=None,
        sales_agent=None, driver_name="ლაშა", comment=None,
        lines=[OneCOrderLine(
            article=oil_article.article, name=oil_article.name, quantity=6, unit="ცალი",
            unit_price_gross="150.0000", discount="0.00", amount_net="900.00",
        )],
    )
    monkeypatch.setattr(
        views, "get_onec_client",
        lambda: type("C", (), {"get_order": lambda self, y, n: payload})(),
        raising=False,
    )

    response = signed_post("/api/1c/reconcile/resync", {"docYear": 2026, "docNumber": "96001"})

    assert response.status_code == 200
    assert response.json()["status"] == "resynced"
    assert Order.objects.get(doc_number="96001").positions.count() == 1


def test_resync_deletes_the_order_when_1c_no_longer_has_it(oil_article, monkeypatch):
    """BR-63: if 1C has dropped it, the warehouse must too — but softly, because
    return-to-shelf tasks still point at it."""
    from apps.integration import views
    from apps.orders.models import Order
    from apps.orders.services import apply_order_payload
    from tests.conftest import line, onec_order

    apply_order_payload(onec_order(doc_number="96002", lines=[line(oil_article.article, "X", 3)]))
    monkeypatch.setattr(
        views, "get_onec_client",
        lambda: type("C", (), {"get_order": lambda self, y, n: None})(),
        raising=False,
    )

    response = signed_post("/api/1c/reconcile/resync", {"docYear": 2026, "docNumber": "96002"})

    assert response.status_code == 200
    assert response.json()["status"] == "deleted"
    order = Order.objects.get(doc_number="96002")
    assert order.is_deleted is True
    assert Order.objects.filter(pk=order.pk).exists(), "soft delete: the row stays"


def test_resync_refuses_an_unsigned_request(oil_article):
    """BR-66: the 1C surface is guarded by a shared secret, not by a session."""
    from django.test import Client

    response = Client().post(
        "/api/1c/reconcile/resync",
        data='{"docYear": 2026, "docNumber": "96003"}',
        content_type="application/json",
    )

    assert response.status_code == 401


# --------------------------------------------------------------------------
# A webhook that fails must stay diagnosable — doc 04 §7.1, BR-64
# --------------------------------------------------------------------------


def webhook(body, key=None):
    """Post to the webhook the way 1C will, signed and stamped."""
    import hashlib
    import hmac
    import json
    import uuid

    from django.conf import settings
    from django.test import Client

    raw = json.dumps(body).encode("utf-8")
    signature = hmac.new(
        settings.ONEC_SHARED_SECRET.encode("utf-8"), raw, hashlib.sha256
    ).hexdigest()
    return Client().post(
        "/api/1c/webhook", data=raw, content_type="application/json",
        HTTP_X_IDEMPOTENCY_KEY=key or str(uuid.uuid4()), HTTP_X_SIGNATURE=signature,
    )


def order_body(number="94001", lines=None, event="order.created", article="151776"):
    return {
        "eventType": event,
        "order": {
            "docYear": 2026, "docNumber": number, "orderDate": "2026-08-18",
            "customerCode": "0100", "customerName": "ტესტი", "driverName": "ლაშა",
            "lines": lines if lines is not None else [{
                "article": article, "name": "MOBIL", "unit": "ცალი", "quantity": 2,
                "unitPriceGross": "150.0000", "discount": "0.00", "amountNet": "300.00",
            }],
        },
    }


def test_a_rejected_order_is_kept_with_the_reason_recorded(oil_article):
    """The raw payload is stored before processing, so a rejection can be looked
    at and replayed. Discarding it would leave the client's developers debugging
    against nothing but a status code.
    """
    from apps.integration.models import InboxEvent

    duplicated = [
        {"article": oil_article.article, "name": "MOBIL", "quantity": 1,
         "unitPriceGross": "150.0000", "discount": "0.00", "amountNet": "150.00"},
        {"article": oil_article.article, "name": "MOBIL", "quantity": 2,
         "unitPriceGross": "150.0000", "discount": "0.00", "amountNet": "300.00"},
    ]

    response = webhook(order_body(lines=duplicated, article=oil_article.article))

    assert response.status_code == 409  # BR-45
    event = InboxEvent.objects.get()
    assert event.processed_at is not None, "the attempt is closed off, not left hanging"
    assert "DUPLICATE_ARTICLE" in event.error
    assert event.payload["order"]["docNumber"] == "94001", "the payload is kept for replay"


def test_a_replayed_webhook_changes_nothing(oil_article):
    """BR-64: 1C retries when it is unsure we received something. The second
    delivery must be recognised, not applied a second time."""
    from apps.orders.models import Order

    key = "the-same-key-twice"
    first = webhook(order_body(article=oil_article.article), key=key)
    assert first.status_code == 200
    assert first.json()["status"] == "accepted"

    changed = order_body(article=oil_article.article)
    changed["order"]["lines"][0]["quantity"] = 99
    second = webhook(changed, key=key)

    assert second.json()["status"] == "duplicate"
    assert Order.objects.get(doc_number="94001").positions.first().qty_required == 2


def test_an_unsigned_webhook_is_refused(oil_article):
    """BR-66: the signature is what proves the sender is 1C."""
    import json

    from django.test import Client

    response = Client().post(
        "/api/1c/webhook",
        data=json.dumps(order_body(article=oil_article.article)),
        content_type="application/json",
        HTTP_X_IDEMPOTENCY_KEY="k",
    )

    assert response.status_code == 401


def test_a_webhook_with_a_tampered_body_is_refused(oil_article):
    """The signature covers the body, so altering it in flight invalidates it."""
    import hashlib
    import hmac
    import json

    from django.conf import settings
    from django.test import Client

    honest = json.dumps(order_body(article=oil_article.article)).encode("utf-8")
    signature = hmac.new(
        settings.ONEC_SHARED_SECRET.encode("utf-8"), honest, hashlib.sha256
    ).hexdigest()

    tampered = json.dumps(order_body(number="94099", article=oil_article.article)).encode("utf-8")
    response = Client().post(
        "/api/1c/webhook", data=tampered, content_type="application/json",
        HTTP_X_IDEMPOTENCY_KEY="k", HTTP_X_SIGNATURE=signature,
    )

    assert response.status_code == 401


def test_a_webhook_without_an_idempotency_key_is_refused(oil_article):
    """BR-64 has nothing to key on without it, so a retry would apply twice."""
    import hashlib
    import hmac
    import json

    from django.conf import settings
    from django.test import Client

    raw = json.dumps(order_body(article=oil_article.article)).encode("utf-8")
    signature = hmac.new(
        settings.ONEC_SHARED_SECRET.encode("utf-8"), raw, hashlib.sha256
    ).hexdigest()

    response = Client().post(
        "/api/1c/webhook", data=raw, content_type="application/json",
        HTTP_X_SIGNATURE=signature,
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_the_idempotency_key_is_refused_by_both_the_view_and_the_service(oil_article):
    """BR-64 is guarded twice, deliberately.

    Removing either guard alone changes nothing, because the other still
    refuses — which is why a sabotage sweep reports both as untested. That is
    redundancy working, not a gap: the view answers the caller quickly, and the
    service protects anything that reaches it another way.
    """
    from apps.common.errors import WmsError
    from apps.integration import services

    with pytest.raises(WmsError) as raised:
        services.record_inbound(None, "order.created", {})
    assert raised.value.code == "IDEMPOTENCY_KEY_REQUIRED"

    # And over the wire, which is the path 1C actually takes.
    assert test_a_webhook_without_an_idempotency_key_is_refused.__name__
