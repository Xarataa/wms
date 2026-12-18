"""Barcodes come from 1C. BR-37, BR-59, BR-61.

1C holds every barcode and its pack size. The WMS asks for the barcodes of the
products on an order once it has arrived, keeps a copy, and scans against the
copy — so scanning is exactly as fast as it was and does not wait on 1C. A code
nobody has asked about yet is looked up the first time it is scanned.
"""

import pytest

from apps.catalog.models import Article, Barcode, BarcodeSource
from apps.common.errors import WmsError
from apps.integration import services
from apps.integration.onec import OneCBarcode
from apps.orders.models import Position
from tests.conftest import new_uuid

pytestmark = pytest.mark.django_db

OIL_KEY = "MOBIL~151776"


class Scripted1C:
    """A 1C holding exactly the barcodes it is given, and counting the calls."""

    def __init__(self, *codes: OneCBarcode, down: bool = False):
        self.codes = list(codes)
        self.down = down
        self.asked: list[list[str]] = []
        self.looked_up: list[str] = []

    def get_barcodes(self, keys):
        self.asked.append(list(keys))
        if self.down:
            raise WmsError("ONEC_UNAVAILABLE")
        return [c for c in self.codes if c.key in keys]

    def lookup_barcode(self, barcode):
        self.looked_up.append(barcode)
        if self.down:
            raise WmsError("ONEC_UNAVAILABLE")
        return next((c for c in self.codes if c.barcode == barcode), None)


def code(barcode: str, multiplier: int = 1, *, brand="MOBIL", article="151776") -> OneCBarcode:
    return OneCBarcode(brand=brand, article=article, barcode=barcode, multiplier=multiplier)


@pytest.fixture
def bare_order(order):
    """The `order` fixture, with its product's barcodes not yet asked for."""
    Barcode.objects.filter(article_id=OIL_KEY).delete()
    Article.objects.filter(pk=OIL_KEY).update(barcodes_fetched_at=None)
    return order


@pytest.fixture
def use_1c(monkeypatch):
    """Make `get_onec_client()` answer with the given stand-in."""

    def install(client):
        monkeypatch.setattr("apps.integration.client.get_onec_client", lambda: client)
        return client

    return install


# --------------------------------------------------------------------------
# Fetching for an order
# --------------------------------------------------------------------------


def test_br37_an_open_orders_products_are_asked_for_and_kept(bare_order):
    onec = Scripted1C(code("4860001", 1), code("4860002", 12))

    assert services.fetch_missing_barcodes(client=onec) == 1

    assert onec.asked == [[OIL_KEY]]
    stored = {b.barcode: b for b in Barcode.objects.filter(article_id=OIL_KEY)}
    assert stored["4860001"].multiplier == 1
    assert stored["4860002"].multiplier == 12
    assert stored["4860001"].source == BarcodeSource.ONEC
    assert Article.objects.get(pk=OIL_KEY).barcodes_fetched_at is not None


def test_br37_a_product_already_asked_about_is_not_asked_again(bare_order):
    onec = Scripted1C(code("4860001"))
    services.fetch_missing_barcodes(client=onec)

    assert services.fetch_missing_barcodes(client=onec) == 0
    assert len(onec.asked) == 1


def test_br37_1c_answering_none_is_still_an_answer(bare_order):
    """Stamped, so it is not asked every two seconds for ever — and BR-61 then
    blocks the line and tells a manager."""
    services.fetch_missing_barcodes(client=Scripted1C())

    assert Article.objects.get(pk=OIL_KEY).barcodes_fetched_at is not None
    assert not Barcode.objects.filter(article_id=OIL_KEY).exists()


def test_br37_1c_down_leaves_the_product_to_be_asked_again(bare_order):
    with pytest.raises(WmsError):
        services.fetch_missing_barcodes(client=Scripted1C(down=True))

    assert Article.objects.get(pk=OIL_KEY).barcodes_fetched_at is None


def test_br37_a_deleted_orders_products_are_not_asked_for(bare_order):
    bare_order.is_deleted = True
    bare_order.save(update_fields=["is_deleted"])

    assert services.fetch_missing_barcodes(client=Scripted1C()) == 0


def test_br80_1c_is_the_master_a_code_moves_to_the_product_it_names(bare_order, parts_article):
    """One barcode never maps to two products. If 1C names another product for a
    code held here, 1C's answer stands."""
    held = parts_article.barcodes.first().barcode

    services.fetch_missing_barcodes(client=Scripted1C(code(held, 1)))

    assert Barcode.objects.get(pk=held).article_id == OIL_KEY


def test_br37_a_code_for_a_product_the_wms_has_never_heard_of_is_skipped(db):
    from apps.catalog import services as catalog_services

    stored = catalog_services.store_barcodes([code("999", brand="NOBODY", article="0")])

    assert stored == 0
    assert not Barcode.objects.filter(pk="999").exists()


def test_br39_nothing_held_is_deleted_for_being_absent_from_an_answer(order):
    """A reprinted bottle keeps both codes. A code missing from one reply is
    more likely a partial reply than a withdrawn barcode."""
    before = set(Barcode.objects.filter(article_id=OIL_KEY).values_list("pk", flat=True))
    Article.objects.filter(pk=OIL_KEY).update(barcodes_fetched_at=None)

    services.fetch_missing_barcodes(client=Scripted1C(code("4860001")))

    after = set(Barcode.objects.filter(article_id=OIL_KEY).values_list("pk", flat=True))
    assert after == before | {"4860001"}


# --------------------------------------------------------------------------
# Claiming, scanning and returns
# --------------------------------------------------------------------------


def test_br61_a_claim_asks_1c_itself_when_nobody_has_yet(bare_order, clocked_in, use_1c):
    """A stopped worker must not stop picking."""
    from apps.picking.services import claim_position

    onec = use_1c(Scripted1C(code("4860001")))
    position = Position.objects.get(order=bare_order)

    claim_position(clocked_in, position.pk)

    assert onec.asked == [[OIL_KEY]]


def test_br61_a_claim_with_1c_down_and_no_barcodes_is_refused(bare_order, clocked_in, use_1c):
    from apps.picking.services import claim_position

    use_1c(Scripted1C(down=True))
    position = Position.objects.get(order=bare_order)

    with pytest.raises(WmsError) as raised:
        claim_position(clocked_in, position.pk)

    assert raised.value.code == "NO_BARCODES"


def test_br37_scanning_a_held_code_never_calls_1c(position, clocked_in, use_1c):
    from apps.picking.services import claim_position, record_scan

    onec = use_1c(Scripted1C(down=True))
    claim_position(clocked_in, position.pk)

    result = record_scan(clocked_in, position.pk, "4620000000012", new_uuid())

    assert result["qtyPicked"] == 1
    assert onec.looked_up == []


def test_br37_a_code_scanned_for_the_first_time_is_looked_up_once(position, clocked_in, use_1c):
    from apps.picking.services import claim_position, record_scan

    onec = use_1c(Scripted1C(code("4860009", 4)))
    claim_position(clocked_in, position.pk)

    first = record_scan(clocked_in, position.pk, "4860009", new_uuid())
    record_scan(clocked_in, position.pk, "4860009", new_uuid())

    assert first["qtyPicked"] == 4
    assert onec.looked_up == ["4860009"]


def test_br37_a_code_1c_does_not_know_is_still_unknown(position, clocked_in, use_1c):
    from apps.picking.services import claim_position, record_scan

    use_1c(Scripted1C())
    claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as raised:
        record_scan(clocked_in, position.pk, "0000000", new_uuid())

    assert raised.value.code == "UNKNOWN_BARCODE"


def test_br37_an_unheld_code_with_1c_down_says_1c_is_down(position, clocked_in, use_1c):
    """"1C could not be asked" is not the same answer as "no such barcode"."""
    from apps.picking.services import claim_position, record_scan

    use_1c(Scripted1C(down=True))
    claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as raised:
        record_scan(clocked_in, position.pk, "0000000", new_uuid())

    assert raised.value.code == "ONEC_UNAVAILABLE"


def test_br25_a_returned_bottle_on_no_order_is_identified_through_1c(oil_article, use_1c):
    from apps.returns.services import identify

    use_1c(Scripted1C(code("4860077", 12)))

    product = identify("4860077")

    assert product["key"] == OIL_KEY
    assert product["multiplier"] == 12


# --------------------------------------------------------------------------
# The manager no longer edits barcodes
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", f"/api/manager/articles/{OIL_KEY}/barcodes"),
        ("post", "/api/manager/barcodes/import"),
        ("get", "/api/manager/barcodes/imports"),
        ("get", "/api/manager/barcodes/unfiled"),
        ("delete", "/api/manager/barcodes/4620000000012"),
    ],
)
def test_br37_the_barcode_editing_routes_are_gone(api, manager, oil_article, method, path):
    api.force_authenticate(manager)

    assert getattr(api, method)(path).status_code == 404
