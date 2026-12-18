"""BR-89: one product, two article numbers.

1C renumbers a product every few months, and the warehouse keeps boxes under the
old number for months afterwards. The article is the join key (BR-60), so
without this a renumbered product arrives as a stranger — unreviewed, with no
barcodes — while its barcodes stay on a number nobody orders any more.

What a picker saw before this: an order line naming the old number, a box on the
shelf whose barcode now belongs to the new one, and a red "wrong product" flash
on goods that are entirely correct. The position could not be completed at all.

**It is not a loosening of BR-03.** Two numbers linked here are one product,
recorded as such by a manager and audited, because a link between two products
that are genuinely different would let a picker scan the wrong thing and be
believed.
"""

import pytest

from apps.catalog import services
from apps.catalog.models import Article, Barcode, Department
from apps.common.errors import WmsError
from apps.common.models import AuditLog

pytestmark = pytest.mark.django_db


@pytest.fixture
def renumbered(db, manager):
    """A product 1C used to call `OLD-1` and now calls `NEW-1`."""
    old = Article.objects.create(
        article="OLD-1", name="MOBIL - ზეთი", department=Department.OILS, department_reviewed=True
    )
    new = Article.objects.create(
        article="NEW-1", name="MOBIL - ზეთი", department=Department.OILS, department_reviewed=True
    )
    # The barcode moved with the product, as a spreadsheet would move it.
    Barcode.objects.create(barcode="4820000000015", article=new, multiplier=1)
    services.link_renumbered("MOBIL~OLD-1", "MOBIL~NEW-1", actor=manager)
    return old, new


def test_br89_a_box_under_the_new_number_satisfies_a_line_naming_the_old_one(
    renumbered, oils_picker, clocked_in, order
):
    """The case that made this necessary: goods on the shelf, order in flight,
    and a picker told they have the wrong product."""
    from apps.orders.models import Position
    from apps.picking.services import claim_position, record_scan
    from tests.conftest import new_uuid

    position = Position.objects.create(
        order=order, article_id="MOBIL~OLD-1", line_name="MOBIL - ზეთი",
        department=Department.OILS, qty_required=1,
    )
    claim_position(oils_picker, position.pk)

    result = record_scan(oils_picker, position.pk, "4820000000015", new_uuid())

    assert result["accepted"] is True
    position.refresh_from_db()
    assert position.qty_picked == 1


def test_br89_it_works_in_the_other_direction_too(renumbered, oils_picker, clocked_in, order):
    """Old boxes and new boxes sit on the same shelf for months, and 1C sends
    lines under both numbers while it transitions."""
    from apps.orders.models import Position
    from apps.picking.services import claim_position, record_scan
    from tests.conftest import new_uuid

    old, new = renumbered
    Barcode.objects.create(barcode="4820000000039", article=old, multiplier=1)
    position = Position.objects.create(
        order=order, article_id="MOBIL~NEW-1", line_name="MOBIL - ზეთი",
        department=Department.OILS, qty_required=1,
    )
    claim_position(oils_picker, position.pk)

    result = record_scan(oils_picker, position.pk, "4820000000039", new_uuid())

    assert result["accepted"] is True


def test_br03_a_genuinely_wrong_product_is_still_refused(
    renumbered, oils_picker, clocked_in, order, parts_article
):
    """The rule this rests on. An unlinked article is still the wrong product,
    and the scan records nothing."""
    from apps.orders.models import Position
    from apps.picking.services import claim_position, record_scan
    from tests.conftest import new_uuid

    Barcode.objects.create(barcode="4820000000046", article=parts_article, multiplier=1)
    position = Position.objects.create(
        order=order, article_id="MOBIL~OLD-1", line_name="MOBIL - ზეთი",
        department=Department.OILS, qty_required=1,
    )
    claim_position(oils_picker, position.pk)

    with pytest.raises(WmsError) as refused:
        record_scan(oils_picker, position.pk, "4820000000046", new_uuid())

    assert refused.value.code == "WRONG_PRODUCT"
    position.refresh_from_db()
    assert position.qty_picked == 0


def test_br89_a_renumbered_article_leaves_the_work_queues(renumbered):
    """It needs no barcode of its own — its stock scans under the number that
    replaced it — so it is not work, and a queue that lists it is lying about
    what remains to be done."""
    gaps = list(services.search_articles(filter="no-barcode").values_list("article", flat=True))

    assert "MOBIL~OLD-1" not in gaps


def test_br89_the_new_number_is_not_listed_as_missing_a_barcode(renumbered):
    """The ordinary shape of a renumbering, and the queue has to tell the truth.

    1C sends the new number and the barcodes stay on the old one for a while.
    The product is perfectly pickable through the link, so listing the new
    number as blocked would send a manager hunting for a barcode nobody needs
    to add — and the badge above the list would disagree with it.
    """
    old, new = renumbered
    # Turn the fixture around: the codes sit on the old number, as they do the
    # moment 1C starts using a new one.
    Barcode.objects.filter(article=new).update(article=old)

    gaps = list(services.search_articles(filter="no-barcode").values_list("article", flat=True))

    assert "MOBIL~NEW-1" not in gaps
    assert services.has_scannable_barcode("MOBIL~NEW-1") is True


def test_br89_the_count_and_the_list_agree(api, manager, renumbered):
    """A badge reading three above a list of five is a defect this screen has
    already been caught by twice."""
    old, new = renumbered
    Barcode.objects.filter(article=new).update(article=old)
    api.post("/api/auth/login", {"username": "nino", "password": "manager-pass-1"}, format="json")

    listed = api.get("/api/manager/articles?filter=no-barcode").json()
    counted = api.get("/api/manager/dashboard").json()["attention"]["articlesWithoutBarcode"]

    assert counted == listed["total"]


def test_br89_a_chain_of_two_renumberings_resolves(db, manager):
    """A product renumbered twice in a year is ordinary."""
    for number in ("A-1", "A-2", "A-3"):
        Article.objects.create(
            article=number, name="MOBIL - ზეთი", department=Department.OILS, department_reviewed=True
        )
    services.link_renumbered("MOBIL~A-1", "MOBIL~A-2", actor=manager)
    services.link_renumbered("MOBIL~A-2", "MOBIL~A-3", actor=manager)

    assert services.canonical_article_id("MOBIL~A-1") == "MOBIL~A-3"
    assert services.same_product("MOBIL~A-1", "MOBIL~A-3") is True


def test_br89_a_cycle_is_refused(db, manager):
    """Two articles pointing at each other make "what is this called now"
    unanswerable, and the scanning path would follow the loop on every scan."""
    for number in ("B-1", "B-2"):
        Article.objects.create(
            article=number, name="MOBIL - ზეთი", department=Department.OILS, department_reviewed=True
        )
    services.link_renumbered("MOBIL~B-1", "MOBIL~B-2", actor=manager)

    with pytest.raises(WmsError) as refused:
        services.link_renumbered("MOBIL~B-2", "MOBIL~B-1", actor=manager)

    assert refused.value.code == "RENUMBER_CYCLE"


def test_br89_an_article_cannot_replace_itself(db, manager):
    Article.objects.create(
        article="C-1", name="MOBIL - ზეთი", department=Department.OILS, department_reviewed=True
    )

    with pytest.raises(WmsError) as refused:
        services.link_renumbered("MOBIL~C-1", "MOBIL~C-1", actor=manager)

    assert refused.value.code == "VALIDATION_ERROR"


def test_br89_the_link_can_be_undone(renumbered, manager):
    """A manager who linked the wrong two products has to be able to say so."""
    services.link_renumbered("MOBIL~OLD-1", None, actor=manager)

    assert services.same_product("MOBIL~OLD-1", "MOBIL~NEW-1") is False


def test_br89_linking_is_recorded_in_the_audit_log(renumbered, manager):
    """Two articles treated as one product is exactly the decision somebody
    will want explained after a mis-pick."""
    entry = AuditLog.objects.filter(
        entity_type="article", entity_id="MOBIL~OLD-1", action="renumbered"
    ).first()

    assert entry is not None
    assert entry.actor_id == manager.id
    assert entry.detail["replacedBy"] == "MOBIL~NEW-1"


def test_br89_only_a_manager_can_link_two_articles(api, oils_picker, clocked_in, renumbered):
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    response = api.post(
        "/api/manager/articles/OLD-1/renumbered", {"replacedBy": "MOBIL~NEW-1"}, format="json"
    )

    assert response.status_code == 403


def test_br89_the_row_says_what_the_product_is_called_now(api, manager, renumbered):
    """Otherwise an article nobody orders any more looks like a product with a
    missing barcode."""
    api.post("/api/auth/login", {"username": "nino", "password": "manager-pass-1"}, format="json")

    body = api.get("/api/manager/articles?q=OLD-1").json()

    assert body["articles"][0]["replacedBy"] == "MOBIL~NEW-1"
