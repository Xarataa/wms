"""BR-90, BR-91, BR-92 — an article is not a product.

The warehouse raised this on 25 August 2026: two manufacturers stamp the same
part number on different parts. JAPKO 1234 and FEBI 1234 are two brake pads.

With the article as the primary key they became **one row** — the name flipped
to whichever 1C sent last, both sets of barcodes hung off it, and a picker
holding the JAPKO box against the FEBI line scanned it and was shown a green
tick. That is BR-03, the one guarantee this system exists to provide, gone
silently.

The first test below is the one that matters. Everything else follows from it.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from apps.catalog import services as catalog_services
from apps.catalog.models import Article, Barcode, Department, brand_from_name
from apps.common.errors import WmsError
from apps.integration.onec import OneCBarcode, OneCProduct
from apps.orders import services as order_services
from apps.orders.models import Position
from apps.picking.services import claim_position, record_scan
from tests.conftest import line, new_uuid, onec_order

pytestmark = pytest.mark.django_db

SHARED = "1234"  # the part number both manufacturers use


@pytest.fixture
def two_brands(db):
    """One article, two manufacturers, two real boxes with two real barcodes."""
    japko = Article.objects.create(
        article=SHARED,
        name="JAPKO - სამუხრუჭე ხუნდა",
        department=Department.PARTS,
        department_reviewed=True,
        unit_price=Decimal("42.0000"),
    )
    febi = Article.objects.create(
        article=SHARED,
        name="FEBI - სამუხრუჭე ხუნდა",
        department=Department.PARTS,
        department_reviewed=True,
        unit_price=Decimal("55.0000"),
    )
    Barcode.objects.create(barcode="4990000654321", article=japko, multiplier=1)
    Barcode.objects.create(barcode="4028977123456", article=febi, multiplier=1)
    return japko, febi


# --------------------------------------------------------------------------
# BR-90 — the pair is the product
# --------------------------------------------------------------------------


def test_br90_two_brands_sharing_an_article_are_two_products(two_brands):
    japko, febi = two_brands

    assert japko.pk == "JAPKO~1234"
    assert febi.pk == "FEBI~1234"
    assert Article.objects.filter(article=SHARED).count() == 2
    # Keyed on the article alone these were one row, and the second product to
    # arrive from 1C overwrote the first one's name and price.
    assert japko.name != febi.name
    assert japko.unit_price != febi.unit_price


@pytest.fixture
def picker(parts_picker):
    """Brake pads route to the parts team (BR-12), so the picker has to be one."""
    from apps.accounts.services import clock_in

    clock_in(parts_picker)
    return parts_picker


def test_br90_a_box_of_the_wrong_brand_is_refused(two_brands, picker):
    """**The test this whole change exists for.**

    A picker holds the JAPKO box against a line that asks for FEBI. The part
    number on both boxes is the same. Before BR-90 the scan matched and the
    position advanced.
    """
    _japko, febi = two_brands
    order = order_services.apply_order_payload(
        onec_order(lines=[line(SHARED, febi.name, 1)])
    )
    position = Position.objects.get(order=order)
    assert position.article_id == febi.pk, "BR-91: the line's brand chose the product"

    claim_position(picker, position.pk)

    with pytest.raises(WmsError) as refused:
        record_scan(picker, position.pk, "4990000654321", new_uuid())

    assert refused.value.code == "WRONG_PRODUCT"
    # BR-03: a mismatched scan records nothing at all.
    position.refresh_from_db()
    assert position.qty_picked == 0

    # And the right box still works, so this is not simply a broken scanner.
    result = record_scan(picker, position.pk, "4028977123456", new_uuid())
    assert result["qtyPicked"] == 1


def test_br45_an_order_may_carry_both_brands(two_brands):
    """The loudest face of the old bug, and the one the client would have met first.

    While the article was the key, BR-45 read this payload as the same article
    twice and **refused the whole order**.
    """
    japko, febi = two_brands
    order = order_services.apply_order_payload(
        onec_order(lines=[line(SHARED, japko.name, 2), line(SHARED, febi.name, 3)])
    )

    quantities = {p.article_id: p.qty_required for p in order.positions.all()}
    assert quantities == {japko.pk: 2, febi.pk: 3}


def test_br45_the_same_product_twice_is_still_refused(two_brands):
    """BR-45 did not go soft. It moved from the article to the product."""
    japko, _febi = two_brands

    with pytest.raises(WmsError) as refused:
        order_services.apply_order_payload(
            onec_order(lines=[line(SHARED, japko.name, 2), line(SHARED, japko.name, 3)])
        )

    assert refused.value.code == "DUPLICATE_ARTICLE"


def test_br90_the_key_separator_is_refused_inside_either_half(db):
    """The separator is checked rather than assumed.

    A tilde in a part number is not a thing, but "not a thing" and "cannot
    happen" are different, and a collision here would merge two products.
    """
    with pytest.raises(IntegrityError), transaction.atomic():
        Article.objects.create(
            key="X", brand="ACME", article="12~34", name="ACME - ნაწილი"
        )


def test_br90_the_catalogue_lists_articles_two_brands_share(two_brands):
    """Not a fault, and worth a manager's eye: these are the only products where
    an order line's brand has to be read at all."""
    Article.objects.create(article="LONE-1", name="TOTAL - ზეთი")

    shared = set(
        catalog_services.search_articles(filter="shared-article").values_list(
            "pk", flat=True
        )
    )

    assert shared == {"JAPKO~1234", "FEBI~1234"}


# --------------------------------------------------------------------------
# BR-91 — where the brand comes from
# --------------------------------------------------------------------------


def test_br91_the_brand_is_the_first_segment_only():
    """The trap, taken from a real the client document.

    Three manufacturers are named on one line and the part belongs to the
    first. Anything searching the whole string finds all three.
    """
    assert (
        brand_from_name(
            "JAPKO - ფილტრი ჰაერის - HYUNDAI SONATA 2014+ KIA OPTIMA 2015+ 2.4"
        )
        == "JAPKO"
    )
    assert brand_from_name("BAYRO - 05W20 - BXL SP - 12X1ლ") == "BAYRO"
    assert brand_from_name("MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ") == "MOBIL"
    # Normalised, because 1C has no brand field and this came out of typing.
    assert brand_from_name("  japko  - ფილტრი") == "JAPKO"
    # No separator means no brand stated. Not an error here — it only matters
    # when the article is shared.
    assert brand_from_name("სამუხრუჭე ხუნდა") == ""


def test_br91_an_unshared_article_never_reads_the_name(db):
    """The overwhelming majority of lines, and why a badly formatted name
    cannot break an ordinary order."""
    product = Article.objects.create(article="LONE-1", name="TOTAL - ზეთი")

    key, _brand = catalog_services.resolve_product("LONE-1", "reformatted, no brand")

    assert key == product.pk


def test_br91_a_stated_brand_decides_even_on_a_shared_article(two_brands):
    japko, febi = two_brands

    assert catalog_services.resolve_product(SHARED, febi.name)[0] == febi.pk
    assert catalog_services.resolve_product(SHARED, japko.name)[0] == japko.pk


def test_br91_a_stated_brand_nobody_holds_yet_is_a_new_product(two_brands):
    """Two manufacturers sharing a part number means a third can too.

    The new row lands on the review list carrying no barcodes, so BR-61 stops
    it being picked until somebody catalogues it — no second gate needed.
    """
    order_services.apply_order_payload(
        onec_order(lines=[line(SHARED, "BOSCH - სამუხრუჭე ხუნდა", 1)])
    )

    bosch = Article.objects.get(pk="BOSCH~1234")
    assert bosch.department_reviewed is False
    assert catalog_services.has_scannable_barcode(bosch.pk) is False


def test_br91_a_nameless_brand_on_a_shared_article_cannot_be_picked(two_brands, picker):
    """The one genuinely unanswerable case, and it is answered by refusing.

    The line names a part number two manufacturers use and does not say which.
    It is recorded under no brand, which carries no barcodes, so BR-61 blocks
    the position at claim time and the manager hears about it when the order
    arrives — the machinery that already exists, rather than a second gate.
    """
    order = order_services.apply_order_payload(
        onec_order(lines=[line(SHARED, "სამუხრუჭე ხუნდა", 1)])
    )
    position = Position.objects.get(order=order)

    assert position.article_id == "~1234", "recorded, but under no manufacturer"

    with pytest.raises(WmsError) as blocked:
        claim_position(picker, position.pk)

    assert blocked.value.code == "NO_BARCODES"


def test_br91_a_manager_answers_it_with_the_br89_link(two_brands, picker, manager):
    """And once they have, the position is pickable through the real product's
    codes — in both directions, exactly as a renumbering is."""
    _japko, febi = two_brands
    order = order_services.apply_order_payload(
        onec_order(lines=[line(SHARED, "სამუხრუჭე ხუნდა", 1)])
    )
    position = Position.objects.get(order=order)

    catalog_services.link_renumbered("~1234", febi.pk, actor=manager)

    claim_position(picker, position.pk)
    result = record_scan(picker, position.pk, "4028977123456", new_uuid())

    assert result["qtyPicked"] == 1


@pytest.mark.parametrize("branded_first", [True, False])
def test_br91_a_brandless_line_beside_a_branded_one_loads_either_way_round(
    db, branded_first
):
    """Intake resolves each line once, so the order of the lines cannot matter.

    It used to resolve twice — once creating the products, once keying the
    lines — either side of a write. BR-91 answers a brandless name by counting
    how many products carry the article, so creating `JAPKO~1234` in the first
    pass changed the second pass's answer for the brandless line: it resolved to
    a key nothing had created, and the diff raised `KeyError`. A 500 on the
    webhook, and `record_inbound` then answers the retry `duplicate`, so the
    order is lost with nothing raised anywhere a person looks.

    One brand already on file, because that is what makes the article shared the
    moment the payload names a second.
    """
    Article.objects.create(article=SHARED, name="FEBI - სამუხრუჭე ხუნდა")

    branded = line(SHARED, "JAPKO - სამუხრუჭე ხუნდა", 2)
    brandless = line(SHARED, "სამუხრუჭე ხუნდა", 3)
    lines = [branded, brandless] if branded_first else [brandless, branded]

    order = order_services.apply_order_payload(
        onec_order(doc_number="81401" if branded_first else "81402", lines=lines)
    )

    quantities = {p.article_id: p.qty_required for p in order.positions.all()}
    assert quantities == {"JAPKO~1234": 2, "~1234": 3}


def test_br91_a_brandless_line_is_never_guessed_at_because_of_line_order(db):
    """The half of the bug that was not a crash, and the more dangerous half.

    Whichever way round the two lines arrive, the brandless one is recorded
    under **no brand** — because this payload itself names a second manufacturer
    for that part number, so the article is shared. BR-61 then blocks the
    position and BR-89 is how a manager says which product it is.

    Resolved in payload order, the brandless line bound silently to whichever
    product already held the number whenever it happened to arrive first. That
    is exactly the guess BR-91 forbids: a picker sent to the wrong goods and
    believed.
    """
    febi = Article.objects.create(article=SHARED, name="FEBI - სამუხრუჭე ხუნდა")

    order = order_services.apply_order_payload(
        onec_order(
            lines=[
                line(SHARED, "სამუხრუჭე ხუნდა", 3),
                line(SHARED, "JAPKO - სამუხრუჭე ხუნდა", 2),
            ]
        )
    )

    keys = {p.article_id for p in order.positions.all()}
    assert keys == {"~1234", "JAPKO~1234"}
    assert febi.pk not in keys, "the brandless line must not bind to whoever was there first"


def test_br45_the_same_product_twice_is_still_refused_without_a_brand(db):
    """BR-45 survives the single resolution: two brandless lines for one article
    are one product named twice, and the order is raised to the manager."""
    Article.objects.create(article=SHARED, name="FEBI - სამუხრუჭე ხუნდა")

    with pytest.raises(WmsError) as refused:
        order_services.apply_order_payload(
            onec_order(
                lines=[
                    line(SHARED, "სამუხრუჭე ხუნდა", 1),
                    line(SHARED, "სამუხრუჭე ხუნდა", 2),
                ]
            )
        )

    assert refused.value.code == "DUPLICATE_ARTICLE"


# --------------------------------------------------------------------------
# BR-92 — 1C registered the same product twice
# --------------------------------------------------------------------------


def test_br92_two_1c_registrations_of_one_product_become_one(db):
    """Goods arrive, somebody enters them, and it ends up with a second 1C code
    beside the first. Both stay live and both carry stock.

    Because the WMS keys on brand and article and never on 1C's code, both
    resolve to one product. Nothing is asked of a manager and the warehouse
    never learns it happened — which is the whole reason the key is this pair
    and not 1C's identifier.
    """
    first, created_first = catalog_services.upsert_article(
        OneCProduct(article="7788", name="FEBI - ფილტრი ზეთის", unit_price=Decimal("20"))
    )
    second, created_second = catalog_services.upsert_article(
        OneCProduct(article="7788", name="FEBI - ფილტრი ზეთის", unit_price=Decimal("20"))
    )

    assert created_first is True
    assert created_second is False, "the second registration is not a second product"
    assert first.pk == second.pk == "FEBI~7788"
    assert Article.objects.filter(article="7788").count() == 1


def test_br92_one_barcode_serves_both_registrations(db, manager):
    """One product, one set of barcodes, one position. The duplication in 1C is
    hidden here rather than fixed — doc 07 §7a says what stays with them."""
    product, _ = catalog_services.upsert_article(
        OneCProduct(article="7788", name="FEBI - ფილტრი ზეთის")
    )
    catalog_services.store_barcodes(
        [OneCBarcode(brand="FEBI", article="7788", barcode="4028977000011", multiplier=1)]
    )

    again, created = catalog_services.upsert_article(
        OneCProduct(article="7788", name="FEBI - ფილტრი ზეთის")
    )

    assert created is False
    assert catalog_services.has_scannable_barcode(again.pk) is True
    assert Barcode.objects.filter(article_id=again.pk).count() == 1
