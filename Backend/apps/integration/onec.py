"""The 1C boundary. Doc 02 §6, doc 04 §7.

One class, two implementations. Nothing else in the codebase knows 1C exists.

Outbound events are written to `OutboxEvent` first, in the transaction that
caused them, and only then handed to `send_events` by `sync_1c` (BR-62).
Nothing calls `send_events` from a request: a picker never waits on 1C. The
other calls are stock lookups (BR-82) and reconciliation (BR-65).

Every request is signed the way 1C's own webhooks are (BR-66): `X-Signature` is
the HMAC-SHA256 of the exact bytes sent, keyed with the shared secret.
"""

from __future__ import annotations

import abc
import hashlib
import hmac
import json
import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from apps.catalog.models import product_key, split_product_key
from apps.common.errors import WmsError

logger = logging.getLogger("wms.onec")


# --------------------------------------------------------------------------
# Wire shapes — doc 04 §7.1
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class OneCProduct:
    article: str
    name: str
    # BR-91: 1C sends no brand today, so this is normally None and the brand
    # comes out of the first segment of `name`. Doc 01 Q-7 asks whether they
    # hold one as a real field; if they ever send it, it is preferred, because
    # it is exact where the other is parsed.
    brand: str | None = None
    unit: str = "ცალი"
    unit_price: Decimal | None = None
    # BR-59, and `None` is the important value.
    #
    # It means **this message says nothing about whether the product is
    # discontinued**, which is the ordinary case: an order line carries no such
    # field, and neither does a `product.created` or `product.updated` event
    # from a 1C that has not implemented doc 07 §3.3's `isDiscontinued` yet.
    # `upsert_article` leaves any field that arrives as `None` alone.
    #
    # It defaulted to `False`, which asserted "this product is on sale" on every
    # message that had no opinion — so an ordinary price update, or a
    # discontinued product simply appearing on an order, silently put it back on
    # sale and back into the manager's review queues.
    is_discontinued: bool | None = None


@dataclass(frozen=True)
class OneCOrderLine:
    article: str
    name: str
    quantity: int
    brand: str | None = None  # BR-91, as above
    unit: str = "ცალი"
    # BR-44: 1C supplies gross unit price, discount, and net line amount as
    # three separate fields.
    unit_price_gross: str = "0"
    discount: str = "0"
    amount_net: str = "0"


@dataclass(frozen=True)
class OneCOrder:
    doc_year: int
    doc_number: str
    order_date: date
    customer_name: str
    customer_code: str | None = None
    guid: str | None = None
    sales_agent: str | None = None
    driver_name: str | None = None
    comment: str | None = None
    lines: list[OneCOrderLine] = field(default_factory=list)


@dataclass(frozen=True)
class OneCOrderRef:
    doc_year: int
    doc_number: str
    guid: str | None = None


@dataclass(frozen=True)
class OneCBarcode:
    """One code on one product, and how many units one scan of it counts.

    1C holds the barcodes; the WMS asks for them (BR-37, BR-59). `multiplier` is
    the pack size — 1 for a bottle, 12 for a case — and it is 1C's figure, not
    ours. BR-58 still holds: the multiplier is expanded before anything is sent
    back, so 1C never receives a box.
    """

    brand: str
    article: str
    barcode: str
    multiplier: int

    @property
    def key(self) -> str:
        return product_key(self.brand, self.article)


# --------------------------------------------------------------------------
# Interface
# --------------------------------------------------------------------------


class OneCClient(abc.ABC):
    @abc.abstractmethod
    def get_stock(self, keys: list[str]) -> dict[str, int]:  # BR-82, BR-90
        """Live total quantity per **product**. The WMS holds no stock ledger.

        Keys are product keys — brand and article together — because the article
        alone names no product on our side and does not on 1C's either. Where a
        product was registered twice at goods-in (BR-92), the pair is also the
        only thing 1C can sum across both records; doc 07 §7a asks them to.
        """

    @abc.abstractmethod
    def get_catalog(self) -> list[OneCProduct]:
        ...

    @abc.abstractmethod
    def get_order(self, doc_year: int, doc_number: str) -> OneCOrder | None:  # BR-65
        ...

    @abc.abstractmethod
    def list_open_orders(self) -> list[OneCOrderRef]:  # BR-65
        ...

    @abc.abstractmethod
    def get_barcodes(self, keys: list[str]) -> list[OneCBarcode]:  # BR-37
        """Every barcode 1C holds for these products, asked per brand and article.

        Called for the products on an order, after it arrives and never while a
        picker waits (`orders.services.fetch_missing_barcodes`). A product 1C
        knows no barcode for is simply absent from the answer.
        """

    @abc.abstractmethod
    def lookup_barcode(self, barcode: str) -> OneCBarcode | None:  # BR-25, BR-37
        """Which product this code belongs to, or `None` if 1C has never seen it.

        For a code scanned before anything asked for it: a return, damaged goods
        found on a shelf, or a box on an order whose codes were fetched earlier.
        """

    @abc.abstractmethod
    def send_events(self, events: list[dict]) -> list[int] | None:  # BR-62
        """Hand a batch of outbox events to 1C, oldest first.

        Returns the `eventId`s 1C says it accepted, or `None` when it answered
        200 without a list — which the brief defines as the whole batch.
        Raises `ONEC_UNAVAILABLE` for anything that is not a 200, including no
        answer at all; the caller sends the batch again later.
        """


# --------------------------------------------------------------------------
# Real client — doc 04 §7.5
# --------------------------------------------------------------------------


class RealOneCClient(OneCClient):
    """HTTP against the client's 1C. 3-second timeout, no retry, 503 to the client.

    Only the stock library depends on this being reachable (BR-82); nothing on
    the picking path does. Event delivery retries, but not here — the outbox
    is the retry, and `sync_1c` owns its pace.
    """

    def __init__(self, base_url: str, secret: str, timeout: int):
        self.base_url = base_url.rstrip("/")
        self.secret = secret
        self.timeout = timeout

    def _send(self, path: str, body: dict):
        """POST `body`, signed, and return the response if it was a 200.

        The bytes are serialised here rather than by `requests`, because the
        signature has to be over exactly what goes on the wire. `ensure_ascii`
        off so Georgian travels as UTF-8 (BR-66) rather than as `\\u` escapes.
        """
        import requests  # imported lazily so the fake adapter needs no network stack

        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        signature = hmac.new(self.secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        try:
            response = requests.post(
                f"{self.base_url}{path}",
                data=raw,
                timeout=self.timeout,
                headers={
                    "Content-Type": "application/json; charset=utf-8",
                    "X-Signature": signature,
                },
            )
        except Exception as exc:  # noqa: BLE001 — every failure means the same thing here
            logger.warning("1C call failed path=%s error=%s", path, exc)
            raise WmsError("ONEC_UNAVAILABLE") from exc
        # Exactly 200: the brief's acknowledgement rule is written for it, and a
        # 202 or 204 from a half-built endpoint is not something to read as
        # "delivered" by accident.
        if response.status_code != 200:
            logger.warning("1C call failed path=%s status=%s", path, response.status_code)
            raise WmsError("ONEC_UNAVAILABLE")
        return response

    def _post(self, path: str, body: dict) -> dict:
        response = self._send(path, body)
        try:
            return response.json()
        except ValueError as exc:
            logger.warning("1C call failed path=%s error=reply is not JSON", path)
            raise WmsError("ONEC_UNAVAILABLE") from exc

    def get_barcodes(self, keys: list[str]) -> list[OneCBarcode]:
        """POST {base}/barcodes — `{"products": [{brand, article}]}` in,
        `{"barcodes": [{brand, article, barcode, multiplier}]}` out."""
        products = []
        for key in keys:
            brand, article = split_product_key(key)
            products.append({"brand": brand, "article": article})
        data = self._post("/barcodes", {"products": products})
        return [_barcode(row) for row in data.get("barcodes", [])]

    def lookup_barcode(self, barcode: str) -> OneCBarcode | None:
        """POST {base}/barcode-lookup — `{"barcode": ...}` in; the product's
        `{brand, article, multiplier}` out, or `{"product": null}`."""
        data = self._post("/barcode-lookup", {"barcode": barcode})
        if not data or data.get("article") in (None, ""):
            return None
        return _barcode({**data, "barcode": data.get("barcode") or barcode})

    def send_events(self, events: list[dict]) -> list[int] | None:
        """POST {base}/events — the brief's §6.

        A 200 with no `accepted` list — an empty body, or JSON without the key —
        is the whole batch, as the brief says. A 200 whose `accepted` is not a
        list of ids is not something to guess at: it is treated as no answer,
        and the batch goes again.
        """
        response = self._send("/events", {"events": events})
        if not response.content.strip():
            return None
        try:
            data = response.json()
        except ValueError as exc:
            logger.warning("1C /events reply is not JSON")
            raise WmsError("ONEC_UNAVAILABLE") from exc
        if not isinstance(data, dict) or "accepted" not in data:
            return None
        accepted = data["accepted"]
        if not isinstance(accepted, list):
            logger.warning("1C /events reply has a malformed accepted list")
            raise WmsError("ONEC_UNAVAILABLE")
        try:
            return [int(event_id) for event_id in accepted]
        except (TypeError, ValueError) as exc:
            logger.warning("1C /events reply has a malformed accepted list")
            raise WmsError("ONEC_UNAVAILABLE") from exc

    def get_stock(self, keys: list[str]) -> dict[str, int]:
        """BR-90: asked per brand and article, answered the same way.

        1C echoes both back on every row so the answer can be matched to the
        question — and because a product registered twice at goods-in (BR-92)
        can only be summed on the pair, never on one of its two record ids.
        """
        products = []
        for key in keys:
            brand, article = split_product_key(key)
            products.append({"brand": brand, "article": article})
        data = self._post("/stock", {"products": products})
        return {
            product_key(row.get("brand", ""), row["article"]): int(row["quantity"])
            for row in data.get("stock", [])
        }

    def get_catalog(self) -> list[OneCProduct]:
        data = self._post("/catalog", {})
        return [
            OneCProduct(
                article=str(row["article"]),
                name=row["name"],
                brand=row.get("brand"),  # BR-91: optional, preferred when sent
                unit=row.get("unit", "ცალი"),
                unit_price=Decimal(str(row["unitPrice"])) if row.get("unitPrice") else None,
                # Absent means unstated, not "on sale". Reading a missing field
                # as `False` would put every discontinued product back on sale
                # on each catalogue sync, which is the same defect one layer up.
                is_discontinued=discontinued_flag(row),
            )
            for row in data.get("products", [])
        ]

    def get_order(self, doc_year: int, doc_number: str) -> OneCOrder | None:
        data = self._post("/order", {"docYear": doc_year, "docNumber": doc_number})
        payload = data.get("order")
        if not payload:
            return None
        return order_from_payload(payload)

    def list_open_orders(self) -> list[OneCOrderRef]:
        data = self._post("/open-orders", {})
        return [
            OneCOrderRef(
                doc_year=int(row["docYear"]),
                doc_number=str(row["docNumber"]),
                guid=_optional_text(row.get("guid")),
            )
            for row in data.get("orders", [])
        ]


def _money(value, field: str, article: str) -> str:
    """Keep a money field exactly as 1C wrote it.

    Doc 04 §7.1 sends amounts as quoted decimals, and `apps.common.money`
    refuses floats outright because a float has already lost precision by the
    time anything can inspect it. That guard was unreachable from here: this
    function used to call `str()` on whatever arrived, so a JSON *number* became
    a harmless-looking string before the guard could see it, and the value went
    through a float in silence.

    An integer is exact and therefore fine. A float is a contract violation, and
    it is refused by name so the client's developers are told precisely what to change
    rather than discovering it as a few tetri of drift in a report.
    """
    if isinstance(value, float):
        raise WmsError(
            "VALIDATION_ERROR",
            {
                "fields": {field: "must be a quoted decimal, not a number"},
                "article": article,
                "received": repr(value),
            },
        )
    return str(value)


def discontinued_flag(raw: dict) -> bool | None:
    """Doc 07 §3.3: `isDiscontinued` is a field on the product, so read it.

    Returns `None` when the key is absent, which `upsert_article` takes as "this
    message has no opinion, leave the stored value alone".

    **A stated value is the only thing that can put a product back on sale**, and
    that is deliberate. Reinstatement has to be something 1C says, never
    something the WMS infers from an event that did not mention it — the whole
    of this bug was `False` being manufactured out of silence.
    """
    stated = raw.get("isDiscontinued")
    return None if stated is None else bool(stated)


def _quantity(value, article: str) -> int:
    """BR-81: an order line asks for whole units, and at least one of them.

    This used to be a bare `int(...)`, which had three ways of going wrong and
    took the whole order down with each of them.

    **Zero and negatives reached the database**, where `ck_position_qty_required
    _positive` refused them — as an `IntegrityError`, which the exception
    handler does not map, so it left as an unenvelope 500. A zeroed line is not
    exotic; it is what an accounting system holds when somebody clears a row
    rather than deleting it. 1C then sees a 500 and retries an order that can
    never be accepted.

    **A fractional quantity was silently truncated.** `int(12.7)` is 12, so an
    order for a part-case became an order for twelve units with nothing said.

    **Anything unparseable raised `ValueError`**, likewise a 500.

    All three are now one named rejection carrying the article, so the client's
    developers are told which line and what to change — the same courtesy
    `_money` extends for a float. Doc 07 §3.1 says a line is removed by leaving
    it out of the payload, never by sending it with a quantity of zero.
    """
    try:
        exact = Decimal(str(value))
    except (InvalidOperation, ValueError, ArithmeticError):
        exact = None

    if exact is None or exact != exact.to_integral_value():
        raise WmsError(
            "VALIDATION_ERROR",
            {
                "fields": {"quantity": "must be a whole number of units"},
                "article": article,
                "received": repr(value),
            },
        )
    if exact < 1:
        raise WmsError(
            "VALIDATION_ERROR",
            {
                "fields": {
                    "quantity": "must be at least 1 — remove the line instead of zeroing it"
                },
                "article": article,
                "received": repr(value),
            },
        )
    return int(exact)


def _barcode(row: dict) -> OneCBarcode:
    """One barcode row from 1C.

    A pack size that is not a whole number of at least one is refused by
    `_quantity` rather than rounded: a scan counting the wrong number of
    bottles is exactly what BR-03 exists to prevent. A missing one is a single
    unit, the ordinary case.
    """
    article = str(row["article"])
    return OneCBarcode(
        brand=str(row.get("brand") or ""),
        article=article,
        barcode=str(row["barcode"]).strip(),
        multiplier=_quantity(row.get("multiplier", 1), article),
    )


def _optional_text(value) -> str | None:
    """Empty and whitespace-only strings are absence, not a value.

    1C sends `guid: ""` on orders that have no UUID. `Order.external_guid` is
    unique, so two empty strings collide and the second order of the day is
    refused. `None` is what that column already allows — the same treatment
    `driverName` already gets via `or None`.
    """
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def order_from_payload(payload: dict) -> OneCOrder:
    """Parse the `order` object of a webhook body into the domain shape.

    Shared by the real client and the webhook handler, because doc 04 §7.1
    defines one payload shape for both directions.
    """
    return OneCOrder(
        doc_year=int(payload["docYear"]),
        doc_number=str(payload["docNumber"]),
        order_date=date.fromisoformat(payload["orderDate"]),
        customer_name=payload["customerName"],
        customer_code=payload.get("customerCode"),
        guid=_optional_text(payload.get("guid")),
        sales_agent=payload.get("salesAgent"),
        driver_name=payload.get("driverName") or None,
        comment=payload.get("comment"),
        lines=[
            OneCOrderLine(
                article=str(line["article"]),
                name=line["name"],
                quantity=_quantity(line.get("quantity"), str(line["article"])),
                # BR-91, doc 07 §3.1: optional, and preferred over the brand
                # parsed out of the name whenever it arrives. `brand_for` has
                # always preferred it and `OneCOrderLine` has always carried it
                # — this line is what was missing, so the day the client add the field
                # nothing would have changed.
                brand=line.get("brand"),
                unit=line.get("unit", "ცალი"),
                unit_price_gross=_money(
                    line.get("unitPriceGross", "0"), "unitPriceGross", str(line["article"])
                ),
                discount=_money(line.get("discount", "0"), "discount", str(line["article"])),
                amount_net=_money(line.get("amountNet", "0"), "amountNet", str(line["article"])),
            )
            for line in payload.get("lines", [])
        ],
    )


# --------------------------------------------------------------------------
# Factory
# --------------------------------------------------------------------------
