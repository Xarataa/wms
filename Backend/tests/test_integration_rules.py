"""1C boundary rules. Doc 02 §10, doc 04 §7."""

import json
from decimal import Decimal

import pytest

from apps.catalog import services as catalog_services
from apps.catalog.models import Article, Barcode, Department
from apps.integration import services
from apps.integration.fake_onec import FakeOneCClient, webhook_body
from apps.integration.models import InboxEvent, OutboxEvent
from apps.orders.models import Order, Position
from tests.conftest import new_uuid

pytestmark = pytest.mark.django_db

WEBHOOK = "/api/1c/webhook"
OIL = ("151776", "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ")


@pytest.fixture
def catalog(db):
    oil = Article.objects.create(
        article=OIL[0], name=OIL[1], department=Department.OILS, department_reviewed=True
    )
    Barcode.objects.create(barcode="4620000000012", article=oil, multiplier=1)
    Barcode.objects.create(barcode="4620000000036", article=oil, multiplier=12)
    return oil


def order_payload(doc_number="10002", quantity=2, **overrides) -> dict:
    payload = {
        "guid": f"guid-{doc_number}",
        "docYear": 2026,
        "docNumber": doc_number,
        "orderDate": "2026-08-18",
        "customerCode": "01000000001",
        "customerName": "ირაკლი შანიძე",
        "salesAgent": "გიორგი ფიფია",
        "driverName": "ლაშა ტესტაძე",
        "comment": "/ფასი 750/",
        "lines": [
            {
                "article": OIL[0],
                "name": OIL[1],
                "unit": "ცალი",
                "quantity": quantity,
                "unitPriceGross": "150.0000",
                "discount": "60.00",
                "amountNet": f"{150 * quantity - 60:.2f}",
            }
        ],
    }
    payload.update(overrides)
    return payload


def post(api, body: dict, *, key: str, signature: str | None = None):
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    return api.post(
        WEBHOOK,
        data=raw,
        content_type="application/json",
        headers={
            "X-Signature": signature if signature is not None else services.sign(raw),
            "X-Idempotency-Key": key,
        },
    )


# --------------------------------------------------------------------------
# Inbound — BR-64, BR-66
# --------------------------------------------------------------------------


def test_br66_a_payload_that_cannot_hold_georgian_is_refused_by_name(api, catalog):
    """The encoding trap, and it is 1C-shaped.

    Older 1C configurations and file exchange default to **Windows-1251**, which
    holds Russian perfectly and **cannot represent Georgian at all** — not as a
    wrong character, as no character. A payload declared in it has already lost
    every customer name before it arrives, and nothing here can recover them.

    Unnamed, this surfaces as a `UnicodeDecodeError` reported as a JSON parse
    error, which sends a 1C developer to look at their JSON. The refusal names
    the charset instead, so the message contains the answer.
    """
    raw = json.dumps(webhook_body("order.created", order_payload())).encode("utf-8")

    response = api.post(
        WEBHOOK,
        data=raw,
        content_type="application/json; charset=windows-1251",
        headers={"X-Signature": services.sign(raw), "X-Idempotency-Key": "cp1251"},
    )

    assert response.status_code == 400
    body = response.json()["error"]
    assert body["code"] == "NON_UTF8_PAYLOAD"
    assert "windows-1251" in body["message"]


def test_a_payload_that_declares_utf8_is_accepted(api, catalog):
    """The charset may be stated — it just has to be the right one."""
    raw = json.dumps(webhook_body("order.created", order_payload())).encode("utf-8")

    response = api.post(
        WEBHOOK,
        data=raw,
        content_type="application/json; charset=utf-8",
        headers={"X-Signature": services.sign(raw), "X-Idempotency-Key": "utf8-declared"},
    )

    assert response.status_code == 200


def test_georgian_survives_the_round_trip(api, catalog):
    """The whole point of the guard above: a Georgian customer name arrives
    intact and is stored as itself, not as mojibake."""
    payload = order_payload()
    payload["customerName"] = "შპს ავტოპარტი"

    post(api, webhook_body("order.created", payload), key="georgian-name")

    from apps.orders.models import Order

    assert Order.objects.filter(customer_name="შპს ავტოპარტი").exists()


def test_br66_an_unsigned_request_is_refused(api, catalog):
    raw = json.dumps(webhook_body("order.created", order_payload())).encode("utf-8")
    response = api.post(
        WEBHOOK, data=raw, content_type="application/json",
        headers={"X-Idempotency-Key": "k1"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_SIGNATURE"
    assert Order.objects.count() == 0


def test_br66_a_wrong_signature_is_refused(api, catalog):
    response = post(
        api, webhook_body("order.created", order_payload()), key="k1", signature="deadbeef"
    )
    assert response.status_code == 401


def test_br66_tampering_with_the_body_invalidates_the_signature(api, catalog):
    body = webhook_body("order.created", order_payload())
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    signature = services.sign(raw)

    body["order"]["lines"][0]["quantity"] = 999  # changed after signing
    response = post(api, body, key="k1", signature=signature)

    assert response.status_code == 401


def test_br64_an_idempotency_key_is_required(api, catalog):
    raw = json.dumps(webhook_body("order.created", order_payload())).encode("utf-8")
    response = api.post(
        WEBHOOK, data=raw, content_type="application/json",
        headers={"X-Signature": services.sign(raw)},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_br64_a_replayed_event_changes_nothing(api, catalog):
    body = webhook_body("order.created", order_payload())

    first = post(api, body, key="same-key")
    second = post(api, body, key="same-key")

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    assert Order.objects.count() == 1
    assert InboxEvent.objects.count() == 1


def test_br64_the_raw_payload_is_stored_before_processing(api, catalog):
    post(api, webhook_body("order.created", order_payload()), key="k1")

    event = InboxEvent.objects.get()
    assert event.event_type == "order.created"
    assert event.payload["order"]["docNumber"] == "10002"
    assert event.processed_at is not None
    assert event.error is None


def test_an_empty_guid_is_treated_as_missing(catalog):
    """1C sends `guid: ""` on orders that have no UUID. Two empty strings used
    to collide on `Order.external_guid` and refuse the second order of the day.
    """
    from apps.integration.onec import order_from_payload
    from apps.orders.services import apply_order_payload

    first = apply_order_payload(order_from_payload(order_payload(doc_number="100", guid="")))
    second = apply_order_payload(
        order_from_payload(order_payload(doc_number="101", guid="   "))
    )

    assert first.external_guid is None
    assert second.external_guid is None
    assert Order.objects.count() == 2
    assert first.pk != second.pk


def test_a_rejected_payload_is_recorded_with_its_reason(api, catalog):
    """BR-45's duplicate stays diagnosable and replayable rather than lost."""
    payload = order_payload()
    payload["lines"].append(dict(payload["lines"][0]))

    response = post(api, webhook_body("order.updated", payload), key="k1")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_ARTICLE"
    event = InboxEvent.objects.get()
    assert "DUPLICATE_ARTICLE" in event.error


def test_br64_an_event_that_crashed_is_processed_again_on_the_next_delivery(
    api, catalog, monkeypatch
):
    """The retry has to heal a failed intake, not seal it.

    This is the incident, in the shape it actually happened. The payload is
    perfectly good; intake throws. The inbox row is committed before processing
    — deliberately, so the failure stays diagnosable — so the failure leaves a
    row behind, and every later delivery of that key collided with it and was
    answered `duplicate`: 1C told the order was accepted, the WMS without it,
    and nothing anywhere saying so. The mechanism meant to heal a transient
    failure was the one that made it permanent.

    Once the fault is fixed, the next delivery of the same key applies the
    order.
    """
    from apps.orders import services as order_services

    intake = order_services.apply_order_payload
    attempts = {"n": 0}

    def throws_once(payload, *, actor=None):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("a bug in intake, since fixed")
        return intake(payload, actor=actor)

    monkeypatch.setattr(order_services, "apply_order_payload", throws_once)
    body = webhook_body("order.created", order_payload())

    with pytest.raises(RuntimeError):
        post(api, body, key="k1")

    assert Order.objects.count() == 0
    assert "a bug in intake" in InboxEvent.objects.get().error

    second = post(api, body, key="k1")

    assert second.json()["status"] == "accepted", "the retry must not be waved through"
    assert Order.objects.count() == 1

    event = InboxEvent.objects.get()
    assert event.attempts == 2
    assert event.error is None, "the successful attempt clears the earlier failure"


def test_br64_an_attempt_that_never_finished_is_retried(api, catalog):
    """A killed worker leaves a row with no error stamp at all — the most
    transient failure there is, and the one with nothing to find."""
    services.record_inbound("k1", "order.created", webhook_body("order.created", order_payload()))
    stranded = InboxEvent.objects.get()
    assert stranded.processed_at is None, "the attempt never closed"

    response = post(api, webhook_body("order.created", order_payload()), key="k1")

    assert response.json()["status"] == "accepted"
    assert Order.objects.count() == 1
    assert InboxEvent.objects.get().attempts == 2


def test_br64_a_deterministic_failure_is_refused_every_time_not_once(api, catalog):
    """Doc 07 §3.1: a line is removed by leaving it out, never by zeroing it.

    1C sending a quantity of zero can never be accepted, so every delivery must
    say so. Answering the second one `duplicate` reads as acceptance, and the
    payload they need to fix goes unfixed.
    """
    zeroed = order_payload()
    zeroed["lines"][0]["quantity"] = 0

    first = post(api, webhook_body("order.created", zeroed), key="k1")
    second = post(api, webhook_body("order.created", zeroed), key="k1")

    assert first.status_code == 400
    assert second.status_code == 400, "still refused, rather than reported as already applied"
    assert second.json()["error"]["code"] == "VALIDATION_ERROR"
    assert Order.objects.count() == 0
    assert InboxEvent.objects.get().attempts == 2


def test_br64_a_retry_reprocesses_the_stored_message_not_the_new_body(api, catalog):
    """The key identifies the message, on the failure path as on the success one.

    `test_a_replayed_webhook_changes_nothing` fixes that in place for a message
    already applied. A retry must not become the way around it.
    """
    duplicated = order_payload(quantity=2)
    duplicated["lines"].append(dict(duplicated["lines"][0]))
    assert post(api, webhook_body("order.created", duplicated), key="k1").status_code == 409

    # Same key, a different order entirely.
    post(api, webhook_body("order.created", order_payload(doc_number="99999")), key="k1")

    assert not Order.objects.filter(doc_number="99999").exists(), (
        "a retry may not smuggle a different message in under a used key"
    )
    assert InboxEvent.objects.get().payload["order"]["docNumber"] == "10002"


def test_an_unknown_event_type_is_refused(api, catalog):
    response = post(api, {"eventType": "order.exploded", "order": {}}, key="k1")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "UNKNOWN_EVENT_TYPE"


def test_br63_deletion_arrives_through_the_webhook(api, catalog):
    post(api, webhook_body("order.created", order_payload()), key="k1")
    post(api, webhook_body("order.deleted", order_payload()), key="k2")

    assert Order.objects.get().is_deleted is True


def test_br59_a_barcode_arriving_from_1c_is_ignored(api, catalog):
    """1C supplies article, name, and price, never barcodes."""
    payload = order_payload()
    payload["lines"][0]["barcode"] = "9999999999999"

    post(api, webhook_body("order.created", payload), key="k1")

    assert not Barcode.objects.filter(pk="9999999999999").exists()


def test_product_events_update_the_catalog(api, catalog):
    body = {
        "eventType": "product.updated",
        "product": {"article": OIL[0], "name": "MOBIL — new name", "unitPrice": "165.0000"},
    }
    post(api, body, key="k1")

    catalog.refresh_from_db()
    assert catalog.name == "MOBIL — new name"
    # The WMS keeps its own department mapping (BR-46).
    assert catalog.department == Department.OILS


def _discontinue(api, article: str, key: str):
    return post(
        api,
        {"eventType": "product.discontinued", "product": {"article": article, "name": "gone"}},
        key=key,
    )


def test_an_ordinary_product_update_does_not_put_a_discontinued_product_back():
    """The event type says what happened; it does not assert the opposite.

    `is_discontinued` was derived from `event_type == "product.discontinued"`,
    so every other product event carried `False` — and an ordinary price update
    silently put a retired product back on sale and back into the manager's
    review queues. Price updates are routine, so this was certain.
    """
    from apps.integration.onec import OneCProduct

    catalog_services.upsert_article(OneCProduct(article="9001", name="JAPKO - ფილტრი"))
    catalog_services.upsert_article(
        OneCProduct(article="9001", name="JAPKO - ფილტრი", is_discontinued=True)
    )
    assert Article.objects.get(pk="JAPKO~9001").is_discontinued is True

    # A price change. It says nothing about whether the product is on sale.
    catalog_services.upsert_article(
        OneCProduct(article="9001", name="JAPKO - ფილტრი", unit_price=Decimal("12.5000"))
    )

    article = Article.objects.get(pk="JAPKO~9001")
    assert article.is_discontinued is True
    assert article.unit_price == Decimal("12.5000")  # the update still applied


def test_product_updated_reinstates_only_when_1c_says_so(api, catalog):
    """Doc 07 §3.3 puts `isDiscontinued` on the product, so a stated value wins.

    That is the reinstatement path, and it is the only one: something 1C says,
    never something the WMS infers from an event that did not mention it.
    """
    _discontinue(api, OIL[0], key="d1")
    catalog.refresh_from_db()
    assert catalog.is_discontinued is True

    post(
        api,
        {
            "eventType": "product.updated",
            "product": {"article": OIL[0], "name": OIL[1], "isDiscontinued": False},
        },
        key="d2",
    )

    catalog.refresh_from_db()
    assert catalog.is_discontinued is False


def test_a_discontinued_product_on_an_order_stays_discontinued(api, catalog):
    """The second way in, and the one no product event is involved in.

    `_ensure_articles` builds a `OneCProduct` per order line. While the field
    defaulted to `False`, a retired product merely appearing on an order was
    enough to put it back on sale.
    """
    _discontinue(api, OIL[0], key="d1")
    catalog.refresh_from_db()
    assert catalog.is_discontinued is True

    post(api, webhook_body("order.created", order_payload()), key="o1")

    catalog.refresh_from_db()
    assert catalog.is_discontinued is True


def test_a_product_1c_has_never_sent_can_arrive_discontinued(api):
    """1C retiring something this warehouse never had an order for."""
    _discontinue(api, "NEVER-SEEN-1", key="d1")

    assert Article.objects.get(article="NEVER-SEEN-1").is_discontinued is True


# --------------------------------------------------------------------------
# Outbound — BR-58, BR-62, BR-73
# --------------------------------------------------------------------------


def test_br58_outbound_quantities_are_in_individual_units(catalog, clocked_in, api):
    """One 12-box scan leaves the boundary as 12. 1C never learns a box was involved."""
    from apps.picking.services import claim_position, record_scan

    post(api, webhook_body("order.created", order_payload(quantity=12)), key="k1")
    position = Position.objects.get()
    claim_position(clocked_in, position.pk)
    record_scan(clocked_in, position.pk, "4620000000036", new_uuid())  # one 12-box

    event = OutboxEvent.objects.get(event_type="order_completed")
    assert event.payload["lines"] == [
        {"brand": "MOBIL", "article": OIL[0], "quantityPicked": 12}
    ], "BR-90: brand and article apart, never the WMS product key"
    assert "multiplier" not in json.dumps(event.payload)
    assert "barcode" not in json.dumps(event.payload)


def test_br05_completion_queues_exactly_one_event(catalog, clocked_in, api):
    from apps.picking.services import claim_position, record_scan

    post(api, webhook_body("order.created", order_payload(quantity=1)), key="k1")
    position = Position.objects.get()
    claim_position(clocked_in, position.pk)
    record_scan(clocked_in, position.pk, "4620000000012", new_uuid())

    assert OutboxEvent.objects.filter(event_type="order_completed").count() == 1


def test_br73_the_wms_only_signals_it_never_creates_1c_documents(catalog, clocked_in, api):
    """Every outbound event is a notification, not a document."""
    from apps.integration.models import OutboxEventType

    assert set(OutboxEventType.values) == {
        "order_completed",
        "stock_return_good",
        "stock_write_off",
        "discrepancy_forwarded",
    }


def test_br64_a_repeated_outbox_key_causes_no_harm(db):
    first = services.enqueue("stock_return_good", "return-good-1", {"article": OIL[0]})
    second = services.enqueue("stock_return_good", "return-good-1", {"article": OIL[0]})

    assert first is not None
    assert second is None  # a replay, not an error
    assert OutboxEvent.objects.count() == 1


def test_br65_the_reconciliation_endpoint_lists_open_orders(api, catalog):
    post(api, webhook_body("order.created", order_payload()), key="k1")

    response = api.get(
        "/api/1c/reconcile/open-orders", headers={"X-Signature": services.sign(b"")}
    )

    assert response.status_code == 200
    assert response.json()["orders"][0]["docNumber"] == "10002"


# --------------------------------------------------------------------------
# The fake 1C — doc 02 §6
# --------------------------------------------------------------------------


def test_the_fake_client_generates_a_usable_order(tmp_path):
    client = FakeOneCClient(state_path=tmp_path / "fake.json")
    payload = client.generate_order()

    assert payload["docNumber"]
    assert 2 <= len(payload["lines"]) <= 5
    for line in payload["lines"]:
        assert line["quantity"] >= 1
        # BR-44: three separate price fields, as quoted decimals.
        assert isinstance(line["unitPriceGross"], str)
        assert isinstance(line["discount"], str)
        assert isinstance(line["amountNet"], str)


def test_the_fake_client_survives_a_restart(tmp_path):
    """State lives outside the WMS, so it behaves like an external system."""
    path = tmp_path / "fake.json"
    payload = FakeOneCClient(state_path=path).generate_order()

    reopened = FakeOneCClient(state_path=path)
    found = reopened.get_order(payload["docYear"], payload["docNumber"])

    assert found is not None
    assert found.doc_number == payload["docNumber"]


def test_the_fake_client_reports_stable_stock(tmp_path):
    client = FakeOneCClient(state_path=tmp_path / "fake.json")
    first = client.get_stock([OIL[0], "FOF-10091"])
    second = FakeOneCClient(state_path=tmp_path / "fake.json").get_stock([OIL[0]])

    assert first[OIL[0]] == second[OIL[0]]
    assert all(quantity > 0 for quantity in first.values())


def test_the_fake_client_can_delete_an_order(tmp_path):
    path = tmp_path / "fake.json"
    client = FakeOneCClient(state_path=path)
    payload = client.generate_order()

    client.delete_order(payload["docYear"], payload["docNumber"])

    assert client.get_order(payload["docYear"], payload["docNumber"]) is None
    assert client.list_open_orders() == []


# --------------------------------------------------------------------------
# Quantities on an order line — BR-81
# --------------------------------------------------------------------------


@pytest.mark.parametrize("quantity", [0, -2])
def test_a_line_with_no_units_is_refused_by_name_not_by_crashing(api, catalog, quantity):
    """A zeroed line is what an accounting system holds when a row is cleared.

    It used to reach the database, where the check constraint refused it as an
    `IntegrityError` — which the exception handler does not map, so it left as
    an unenvelope 500. 1C then sees a 500 and retries an order that can never be
    accepted, and nothing tells their developer which line to look at.
    """
    payload = order_payload()
    payload["lines"][0]["quantity"] = quantity

    response = post(api, webhook_body("order.created", payload), key="k1")

    assert response.status_code == 400
    body = response.json()["error"]
    assert body["code"] == "VALIDATION_ERROR"
    assert body["details"]["article"] == OIL[0], "name the line, not just the failure"
    assert Order.objects.count() == 0
    # Still recorded, so it stays diagnosable and replayable (BR-64).
    assert "VALIDATION_ERROR" in InboxEvent.objects.get().error


@pytest.mark.parametrize("quantity", ["", "abc", None, 1.5])
def test_a_quantity_that_is_not_a_whole_number_is_refused(api, catalog, quantity):
    """`int(12.7)` is 12, so a fractional quantity used to be truncated in
    silence — an order for a part-case became an order for twelve units."""
    payload = order_payload()
    payload["lines"][0]["quantity"] = quantity

    response = post(api, webhook_body("order.created", payload), key="k1")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert Order.objects.count() == 0


def test_a_whole_number_sent_as_a_decimal_string_is_accepted(api, catalog):
    """Refusing this would be pedantry: `"12"` and `12.0` both mean twelve."""
    payload = order_payload()
    payload["lines"][0]["quantity"] = "12"

    response = post(api, webhook_body("order.created", payload), key="k1")

    assert response.status_code == 200
    assert Position.objects.get().qty_required == 12


# --------------------------------------------------------------------------
# A brand 1C states — BR-91, doc 07 §3.1, §3.3
# --------------------------------------------------------------------------


def test_a_brand_sent_on_an_order_line_is_used_rather_than_parsed(api, catalog):
    """`brand_for` has always preferred a stated brand and `OneCOrderLine` has
    always carried one. The webhook simply never read it, so the day the client add the
    field nothing would have changed.

    The name here says FEBI and the field says JAPKO. A parsed brand would give
    the wrong product; a stated one decides.
    """
    payload = order_payload()
    payload["lines"][0]["name"] = "FEBI - სამუხრუჭე ხუნდა"
    payload["lines"][0]["brand"] = "JAPKO"

    post(api, webhook_body("order.created", payload), key="k1")

    assert Position.objects.get().article_id == f"JAPKO~{OIL[0]}"


def test_a_brand_sent_on_a_product_event_is_used_rather_than_parsed(api):
    payload = {
        "eventType": "product.created",
        "product": {"article": "7788", "name": "FEBI - ფილტრი", "brand": "JAPKO"},
    }

    post(api, payload, key="k1")

    assert Article.objects.get(article="7788").pk == "JAPKO~7788"


def test_without_a_stated_brand_the_name_is_still_read(api, catalog):
    """BR-91's everyday path, unchanged: 1C sends no brand today."""
    payload = order_payload()

    post(api, webhook_body("order.created", payload), key="k1")

    assert Position.objects.get().article_id == f"MOBIL~{OIL[0]}"


# --------------------------------------------------------------------------
# The 1C endpoints answer, rather than crash — doc 04 §7
# --------------------------------------------------------------------------


def _signed_get(api, path: str):
    return api.get(path, headers={"X-Signature": services.sign(b"")})


def test_a_resync_missing_the_document_year_is_refused_by_name(api):
    raw = json.dumps({"docNumber": "10002"}).encode("utf-8")
    response = api.post(
        "/api/1c/reconcile/resync", data=raw, content_type="application/json",
        headers={"X-Signature": services.sign(raw)},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_a_deletion_missing_the_document_year_is_refused_by_name(api, catalog):
    response = post(api, {"eventType": "order.deleted", "order": {"docNumber": "10002"}}, key="k1")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    # Still recorded, so it stays diagnosable (BR-64).
    assert "VALIDATION_ERROR" in InboxEvent.objects.get().error
