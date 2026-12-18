"""A 1C that isn't there. Doc 02 §6.

`FakeOneCClient` is a deliverable, not test scaffolding. **The whole system must
demonstrate end to end with no 1C access at all** — that is the mitigation for
risks R-1 and R-2, and it is what keeps the timeline viable while the client's 1C
developers work in parallel.

It therefore behaves like an external system rather than a stub: its order state
lives in its own JSON file, outside the WMS database, and changes only when
something drives it (`manage.py fake_1c ...`). The WMS learns about those changes
the same way it will learn about real ones — through the webhook.

Stock figures are derived deterministically from the article string, so the same
article reports the same quantity across processes without any stored ledger.
"""

from __future__ import annotations

import hashlib
import json
import random
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from django.conf import settings

from apps.catalog.models import brand_from_name, product_key
from apps.integration.onec import (
    OneCBarcode,
    OneCClient,
    OneCOrder,
    OneCOrderRef,
    OneCProduct,
    order_from_payload,
)

# Real-shaped rows: the pack configuration sits as free text inside the name
# (`4X4ლ`, `12X1ლ`), which doc 01 forbids parsing — pack sizes are structured
# data in the barcode catalog instead.
FAKE_PRODUCTS: list[tuple[str, str, str, str]] = [
    # article, name, unit price, department the manager would confirm
    #
    # BR-91: **the manufacturer comes first**, before the first " - ". Every
    # line of the real 1C document the client sent follows it and the client confirms it is
    # their convention. Ten of these rows were invented the other way round —
    # `აკუმულატორი - VARTA - 60Ah`, the Georgian category first — and the
    # catalogue screen dutifully showed ᲐᲙᲣᲛᲣᲚᲐᲢᲝᲠᲘ as the brand of a battery
    # made by VARTA. Invented data that contradicts the real thing is worse
    # than no data: it makes a correct rule look broken.
    ("151776", "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ", "150.0000", "oils"),
    ("151780", "MOBIL - 10W40 - SUPER 2000 X1 - 12X1ლ", "38.5000", "oils"),
    ("151792", "CASTROL - 05W30 - EDGE - 4X4ლ", "182.0000", "oils"),
    ("151810", "SHELL - HELIX HX7 - 10W40 - 12X1ლ", "34.0000", "oils"),
    ("151834", "TOTAL - QUARTZ 9000 - 05W40 - 60ლ", "780.0000", "oils"),
    ("151850", "MOBIL - DELVAC MX - 15W40 - 200ლ", "2450.0000", "oils"),
    ("151866", "FELIX - ANTIFREEZE G12 - წითელი - 4X5ლ", "42.0000", "oils"),
    ("151874", "FELIX - ANTIFREEZE G11 - მწვანე - 20ლ", "155.0000", "oils"),
    ("FOF-10091", "AMC - ფილტრი ზეთის - MB CLS", "18.4000", "parts"),
    ("FOF-10123", "AMC - ფილტრი ჰაერის - BMW E60", "26.0000", "parts"),
    ("FOF-10188", "MANN - ფილტრი სალონის - VW GOLF", "31.5000", "parts"),
    ("FOF-10204", "BOSCH - ფილტრი საწვავის - AUDI A6", "44.0000", "parts"),
    ("AKB-6501", "VARTA - აკუმულატორი - 60Ah", "245.0000", "parts"),
    ("AKB-6520", "BOSCH - აკუმულატორი S4 - 74Ah", "310.0000", "parts"),
    ("BRK-2201", "TRW - სამუხრუჭე ხუნდები - წინა", "88.0000", "parts"),
    ("BRK-2240", "BREMBO - სამუხრუჭე დისკი - უკანა", "134.0000", "parts"),
    ("TYR-1955", "MICHELIN - საბურავი - 195/65 R15", "268.0000", "both"),
    ("TYR-2055", "NOKIAN - საბურავი - 205/55 R16", "295.0000", "both"),
    ("WPR-3010", "BOSCH - საწმენდი ჯაგრისი - 600მმ", "24.0000", "both"),
    ("SPK-4400", "NGK - სანთელი - იridium", "29.0000", "parts"),
    # BR-90, and the reason it exists. Two manufacturers stamp the same part
    # number on two different brake pads. Anyone running the stand-in meets the
    # case the warehouse described, rather than a catalogue where every article
    # happens to be unique and the rule looks like paperwork.
    ("1234", "JAPKO - სამუხრუჭე ხუნდი - წინა", "42.0000", "parts"),
    ("1234", "FEBI - სამუხრუჭე ხუნდი - წინა", "55.0000", "parts"),
]

FAKE_CUSTOMERS: list[tuple[str, str]] = [
    ("01000000001", "ირაკლი შანიძე"),
    ("400000001", "შპს ვოლტი"),
    ("000000001", "ნინო მაისურაძე"),
    ("400000002", "შპს ავტოპარტი"),
    ("01000000002", "ლევან ბერიძე"),
    ("400000003", "შპს ტექსერვისი"),
]

FAKE_DRIVERS = ["ლაშა ტესტაძე", "დავით ქურდაძე", "ოთარ ნოზაძე"]
FAKE_AGENTS = ["გიორგი ფიფია", "თამარ კვარაცხელია", "ნიკა ჩხაიძე"]
SHOP_AGENTS = ["მაღაზია1", "მაღაზია2"]  # BR-07: `მაღაზია` with no driver means shop
FAKE_COMMENTS = [None, None, None, "/ფასი 750/", "სასწრაფოა", "/ფასი 1200/"]
# How many delivered events the fake keeps in its state file (`send_events`).
FAKE_RECEIVED_EVENTS_KEPT = 200
# The pack sizes each department's products come in, in the fake's catalogue.
FAKE_PACKS = {"oils": [1, 4, 12], "parts": [1, 20], "both": [1, 4]}


def fake_barcode(key: str, index: int) -> str:
    """A stable, made-up barcode: product key and pack position in, code out.

    Python's `hash()` is salted afresh for every process, so using it gave the
    same product a different barcode on every run — a code noted yesterday would
    not scan today. A digest is stable across runs and machines.
    """
    digest = int(hashlib.blake2s(key.encode("utf-8"), digest_size=4).hexdigest(), 16)
    return f"462{digest % 10_000_000:07d}{index}"


def _fake_barcodes() -> dict[str, list[OneCBarcode]]:
    """Every barcode the fake 1C holds, by product key."""
    codes: dict[str, list[OneCBarcode]] = {}
    for article, name, _price, department in FAKE_PRODUCTS:
        brand = brand_from_name(name)
        key = product_key(brand, article)
        codes[key] = [
            OneCBarcode(brand=brand, article=article, barcode=fake_barcode(key, i), multiplier=m)
            for i, m in enumerate(FAKE_PACKS[department])
        ]
    return codes


def _state_path() -> Path:
    return Path(getattr(settings, "FAKE_ONEC_STATE_PATH", settings.BASE_DIR / "fake_1c.json"))


class FakeOneCClient(OneCClient):
    """A 1C-shaped system whose state lives in one JSON file."""

    def __init__(self, state_path: Path | None = None):
        self.path = state_path or _state_path()

    # -- state ------------------------------------------------------------

    def _read(self) -> dict:
        if not self.path.exists():
            return {"orders": {}, "next_number": 81300, "deleted": []}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, state: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @staticmethod
    def _key(doc_year: int, doc_number: str) -> str:
        return f"{doc_year}/{doc_number}"

    # -- OneCClient -------------------------------------------------------

    def get_stock(self, keys: list[str]) -> dict[str, int]:
        """BR-82: a plausible live figure, stable for a given product."""
        stock = {}
        for key in keys:
            digest = hashlib.sha256(key.encode("utf-8")).digest()
            stock[key] = 12 + (int.from_bytes(digest[:4], "big") % 480)
        return stock

    def get_catalog(self) -> list[OneCProduct]:
        return [
            OneCProduct(article=a, name=n, unit="ცალი", unit_price=Decimal(p))
            for a, n, p, _dept in FAKE_PRODUCTS
        ]

    def get_order(self, doc_year: int, doc_number: str) -> OneCOrder | None:
        payload = self._read()["orders"].get(self._key(doc_year, str(doc_number)))
        return order_from_payload(payload) if payload else None

    def list_open_orders(self) -> list[OneCOrderRef]:
        return [
            OneCOrderRef(
                doc_year=int(p["docYear"]), doc_number=str(p["docNumber"]), guid=p.get("guid")
            )
            for p in self._read()["orders"].values()
        ]

    def get_barcodes(self, keys: list[str]) -> list[OneCBarcode]:
        held = _fake_barcodes()
        return [code for key in keys for code in held.get(key, [])]

    def lookup_barcode(self, barcode: str) -> OneCBarcode | None:
        for codes in _fake_barcodes().values():
            for code in codes:
                if code.barcode == barcode:
                    return code
        return None

    def send_events(self, events: list[dict]) -> list[int] | None:
        """Accept every event, and keep the latest few so they can be looked at.

        Only `sync_1c` calls this, so a demonstration machine drains its
        outbox the way a production one would. Capped, because the state file is
        rewritten whole on every call and nobody reads the thousandth event.
        """
        state = self._read()
        received = state.setdefault("received_events", [])
        received.extend(events)
        del received[:-FAKE_RECEIVED_EVENTS_KEPT]
        self._write(state)
        return [event["eventId"] for event in events]

    # -- driving the fake, for `manage.py fake_1c` ------------------------

    def generate_order(self, rng: random.Random | None = None, when: date | None = None) -> dict:
        """Build one realistic order and remember it. Returns the webhook payload."""
        rng = rng or random.Random()
        state = self._read()
        number = str(state["next_number"])
        state["next_number"] += 1

        customer_code, customer_name = rng.choice(FAKE_CUSTOMERS)
        is_distributor = rng.random() < 0.65
        # BR-07: a driver name means distributor; `მაღაზია` with no driver means shop.
        driver = rng.choice(FAKE_DRIVERS) if is_distributor else None
        agent = rng.choice(FAKE_AGENTS) if is_distributor else rng.choice(SHOP_AGENTS)

        # Mixed departments in one order is the normal case, and it is what
        # exercises BR-48 (all departments must complete) and BR-77.
        picked = rng.sample(FAKE_PRODUCTS, rng.randint(2, 5))
        lines = [_line_payload(product, rng) for product in picked]

        payload = {
            "guid": f"fake-{number}",
            "docYear": (when or date.today()).year,
            "docNumber": number,
            "orderDate": (when or date.today()).isoformat(),
            "customerCode": customer_code,
            "customerName": customer_name,
            "salesAgent": agent,
            "driverName": driver,
            "comment": rng.choice(FAKE_COMMENTS),
            "lines": lines,
        }
        state["orders"][self._key(payload["docYear"], number)] = payload
        self._write(state)
        return payload

    def mutate_order(
        self, doc_year: int, doc_number: str, rng: random.Random | None = None
    ) -> dict | None:
        """Add a line, raise a quantity, or drop a line — BR-81 sends the full order back."""
        rng = rng or random.Random()
        state = self._read()
        key = self._key(doc_year, str(doc_number))
        payload = state["orders"].get(key)
        if not payload:
            return None

        lines = payload["lines"]
        choice = rng.choice(["add", "raise", "reduce", "remove"])
        if choice == "add":
            used = {line["article"] for line in lines}
            available = [p for p in FAKE_PRODUCTS if p[0] not in used]
            if available:  # BR-45 keeps an article unique per order
                lines.append(_line_payload(rng.choice(available), rng))
        elif choice == "raise":
            line = rng.choice(lines)
            _set_quantity(line, line["quantity"] + rng.randint(1, 6))
        elif choice == "reduce" and any(line["quantity"] > 1 for line in lines):
            line = rng.choice([ln for ln in lines if ln["quantity"] > 1])
            _set_quantity(line, max(1, line["quantity"] - rng.randint(1, line["quantity"] - 1)))
        elif choice == "remove" and len(lines) > 1:
            lines.remove(rng.choice(lines))

        self._write(state)
        return payload

    def delete_order(self, doc_year: int, doc_number: str) -> dict | None:
        """BR-63: deletion is an explicit event; silence never implies it."""
        state = self._read()
        payload = state["orders"].pop(self._key(doc_year, str(doc_number)), None)
        if payload:
            state["deleted"].append({"docYear": doc_year, "docNumber": str(doc_number)})
            self._write(state)
        return payload

    def reset(self) -> None:
        self._write({"orders": {}, "next_number": 81300, "deleted": []})


def _line_payload(product: tuple[str, str, str, str], rng: random.Random) -> dict:
    """One order line with the BR-44 three-field price shape.

    Order 10002 in the source documents reads `150.00 → 300.00 → −60.00 → 240.00`,
    so a discount is a line-level absolute amount, not a percentage.
    """
    article, name, price, _dept = product
    quantity = rng.randint(1, 24)
    gross = Decimal(price) * quantity
    discount = (
        (gross * Decimal(rng.choice(["0.05", "0.10", "0.20"]))).quantize(Decimal("0.01"))
        if rng.random() < 0.35
        else Decimal("0.00")
    )
    return {
        "article": article,
        "name": name,
        "unit": "ცალი",
        "quantity": quantity,
        "unitPriceGross": price,
        "discount": f"{discount:.2f}",
        "amountNet": f"{gross - discount:.2f}",
    }


def _set_quantity(line: dict, quantity: int) -> None:
    """Recompute the line money after a quantity change, keeping BR-44's shape."""
    unit = Decimal(line["unitPriceGross"])
    gross = unit * quantity
    discount = Decimal(line["discount"])
    if discount > gross:
        discount = Decimal("0.00")
    line["quantity"] = quantity
    line["discount"] = f"{discount:.2f}"
    line["amountNet"] = f"{gross - discount:.2f}"


def webhook_body(event_type: str, payload: dict) -> dict:
    return {
        "eventType": event_type,
        "sentAt": datetime.now().astimezone().isoformat(),
        "order": payload,
    }
