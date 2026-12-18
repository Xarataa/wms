"""Returns, flawed goods, and write-off rules. Doc 02 §10."""

import io
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.utils import IntegrityError

from apps.common.errors import WmsError
from apps.common.models import AuditLog
from apps.common.timeutils import now
from apps.integration.models import OutboxEvent
from apps.returns import services
from apps.returns.models import FlawedItem, FlawedSource, FlawedStatus, GoodReturn

pytestmark = pytest.mark.django_db


def photo() -> SimpleUploadedFile:
    """A real 4x4 JPEG, so the resize path runs rather than being stubbed out."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (2000, 1200), (200, 30, 30)).save(buffer, format="JPEG")
    return SimpleUploadedFile("damage.jpg", buffer.getvalue(), content_type="image/jpeg")


# --------------------------------------------------------------------------
# Identify and good returns
# --------------------------------------------------------------------------


def test_br25_a_return_scan_needs_no_order_reference(oil_article):
    found = services.identify("4620000000012")

    assert found["key"] == oil_article.pk
    assert found["itemName"] == oil_article.name
    # Nothing about an order was asked for, and nothing was needed.


def test_br25_an_unknown_barcode_cannot_be_identified(oil_article):
    with pytest.raises(WmsError) as caught:
        services.identify("0000000000000")
    assert caught.value.code == "UNKNOWN_BARCODE"


def test_br90_identify_names_the_brand_apart_from_the_article(oil_article):
    """Doc 04 §3 documented `brand` from the start and nothing ever sent it.

    The article alone is not a product (BR-90), and `article` must carry the
    part number rather than the `BRAND~part` key — that leak shipped on four
    endpoints once already.
    """
    found = services.identify("4620000000012")

    assert found["brand"] == "MOBIL"
    assert found["article"] == "151776"
    # The key is still sent, under its own name, because it is what the write
    # endpoints take. What changed is that it stopped pretending to be the part
    # number a picker reads.
    assert found["key"] == oil_article.pk


# --------------------------------------------------------------------------
# BR-94 — the product a picker names, for goods that carry no barcode
#
# Raised by the user on 3 September 2026: accumulators arrive unlabelled. The
# warehouse will print its own codes for them eventually, and eventually is not
# a plan for a customer standing at the counter with a battery.
# --------------------------------------------------------------------------


@pytest.fixture
def unbarcoded_article(db):
    """A product with no barcode at all — the case this rule exists for."""
    from apps.catalog.models import Article, Department

    return Article.objects.create(
        brand="VARTA",
        article="AKB-560",
        name="VARTA - აკუმულატორი - 60Ah",
        department=Department.PARTS,
        department_reviewed=True,
    )


def test_br94_a_product_with_no_barcode_can_still_be_found(unbarcoded_article):
    """BR-61 refuses to let it be *picked*, which is right — picking promises the
    box in the hand is the box on the order, and only a scan keeps that promise.
    Taking one back promises nothing about goods going out."""
    found = services.search_by_name("varta")

    assert [item["key"] for item in found["items"]] == [unbarcoded_article.pk]
    assert found["total"] == 1


def test_br94_every_word_narrows_the_search(db):
    """`mobil` finds every MOBIL; `mobil 10` finds the 10W40s.

    A single `icontains` looks for the literal string `mobil 10`, and the
    catalogue spells it `MOBIL - 10W40 - …` — so the second word made the result
    **empty** rather than smaller. Every product name is punctuated like that.
    """
    from apps.catalog.models import Article, Department

    for article, name in [
        ("1", "MOBIL - 05W40 - SUPER 3000"),
        ("2", "MOBIL - 10W40 - SUPER 2000"),
        ("3", "MOBIL - 10W60 - RACING"),
    ]:
        Article.objects.create(
            brand="MOBIL", article=article, name=name, department=Department.OILS
        )

    assert services.search_by_name("mobil")["total"] == 3
    assert services.search_by_name("mobil 10")["total"] == 2
    # Order is not part of the question a picker is asking.
    assert services.search_by_name("10 mobil")["total"] == 2


def test_br94_punctuation_pasted_back_in_does_not_empty_the_result(oil_article):
    """Somebody pasting a name back gets `MOBIL - 05W40`. Requiring a row to
    contain `-` is useless, and on a query of nothing but punctuation it is a
    filter that excludes everything."""
    assert services.search_by_name("MOBIL - 05W40")["total"] == 1


def test_br94_an_empty_search_returns_nothing_rather_than_everything(oil_article):
    """An unfiltered catalogue is not an answer to an empty box — it is every
    product in the warehouse, with the first row one tap from being recorded."""
    assert services.search_by_name("")["items"] == []
    assert services.search_by_name("   ")["total"] == 0


def test_br94_the_result_names_the_brand_apart_from_the_article(unbarcoded_article):
    """BR-90. A picker choosing **by name** has only this card to tell two
    brands stamping one part number apart, where a scan had the barcode."""
    item = services.search_by_name("akb-560")["items"][0]

    assert item["brand"] == "VARTA"
    assert item["article"] == "AKB-560"
    assert item["key"] == unbarcoded_article.pk


def test_br94_a_named_product_counts_one_unit_not_a_pack(unbarcoded_article):
    """A scan defaults to the pack it scanned (BR-58). There is no pack to read
    here, and guessing one is how a single battery is recorded as twelve."""
    assert services.search_by_name("varta")["items"][0]["multiplier"] == 1


def test_br94_a_discontinued_product_is_still_findable(db):
    """A customer can hand back something 1C stopped selling last year. A
    warehouse that cannot record it has lost the unit, not avoided the problem."""
    from apps.catalog.models import Article, Department

    Article.objects.create(
        brand="FEBI",
        article="OLD-1",
        name="FEBI - ძველი ნაწილი",
        department=Department.PARTS,
        is_discontinued=True,
    )

    assert services.search_by_name("ძველი")["total"] == 1


def test_br94_the_page_is_capped_and_says_how_many_there_were(db):
    """A picker who has typed two letters should be told to keep typing, not
    handed the first 25 of four hundred with one tap standing between the wrong
    one and a record."""
    from apps.catalog.models import Article, Department

    for n in range(30):
        Article.objects.create(
            brand="FEBI", article=f"F{n}", name=f"FEBI - ნაწილი {n}", department=Department.PARTS
        )

    found = services.search_by_name("febi", limit=25)

    assert found["total"] == 30
    assert len(found["items"]) == 25


def test_br94_a_named_product_can_be_reported_flawed_without_a_scan(
    oils_picker, unbarcoded_article
):
    """The whole point, end to end: no barcode exists, so the picker names it,
    and the record carries the catalogue's product rather than typed text."""
    item = services.search_by_name("varta")["items"][0]

    flawed = services.record_flawed(
        oils_picker,
        article_id=item["key"],
        qty=1,
        reason="კორპუსი გატეხილია",
        photo=photo(),
        source=FlawedSource.CUSTOMER_RETURN,
    )

    assert flawed.article_id == unbarcoded_article.pk
    # The name in the record is the catalogue's, exactly as a scan would have
    # written it. A free-typed one is a row no report can add up.
    assert flawed.item_name == unbarcoded_article.name


def test_br94_a_named_product_can_be_returned_in_good_condition(
    clocked_in, unbarcoded_article
):
    """The user asked for the option on the flawless path too — a customer hands
    back a perfectly good battery, and it carries no barcode either."""
    from apps.picking.models import ReturnReason, ReturnToShelfTask

    item = services.search_by_name("varta")["items"][0]
    services.record_good_return(clocked_in, article_id=item["key"], qty=1)

    assert GoodReturn.objects.get().article_id == unbarcoded_article.pk
    # BR-26's task still follows: the battery is on a counter and somebody has
    # to carry it to a shelf.
    assert ReturnToShelfTask.objects.filter(reason=ReturnReason.GOOD_RETURN).count() == 1


def test_br26_a_good_return_raises_a_task_to_put_it_on_a_shelf(oil_article, clocked_in):
    """BR-26 has two halves and only one of them is a record.

    Raised by the user: the bottle is on a counter, and somebody has to carry it
    to a shelf. A task makes that visible and closeable by anybody (BR-49)
    rather than depending on whoever took the return remembering.
    """
    from apps.picking.models import ReturnReason, ReturnToShelfTask

    services.record_good_return(clocked_in, article_id=oil_article.pk, qty=3)

    assert GoodReturn.objects.count() == 1
    task = ReturnToShelfTask.objects.get(reason=ReturnReason.GOOD_RETURN)
    assert task.qty == 3
    assert task.article_id == oil_article.pk
    # No order behind it — a customer return arrives at the counter, not from 1C.
    assert task.order_id is None


def test_a_good_return_retry_with_the_same_uuid_records_once(oil_article, clocked_in):
    """Doc 02 §9.1: a retry after a lost response must not put two bottles back
    on the shelf list."""
    from apps.picking.models import ReturnReason, ReturnToShelfTask
    from tests.conftest import new_uuid

    key = new_uuid()
    first = services.record_good_return(
        clocked_in, article_id=oil_article.pk, qty=2, client_uuid=key
    )
    second = services.record_good_return(
        clocked_in, article_id=oil_article.pk, qty=2, client_uuid=key
    )

    assert first.pk == second.pk
    assert GoodReturn.objects.count() == 1
    assert ReturnToShelfTask.objects.filter(reason=ReturnReason.GOOD_RETURN).count() == 1


def test_a_product_key_longer_than_a_barcode_is_accepted(clocked_in):
    """The write endpoints used to cap `article` at 64 — a barcode's width —
    while the product key is brand and article together (192)."""
    from apps.catalog.models import Article, Department, product_key

    article = Article.objects.create(
        brand="B" * 64,
        article="A" * 64,
        name="long key",
        department=Department.OILS,
        department_reviewed=True,
    )
    assert len(article.pk) > 64
    recorded = services.record_good_return(clocked_in, article_id=article.pk, qty=1)
    assert recorded.article_id == article.pk
    assert recorded.article_id == product_key("B" * 64, "A" * 64)


def test_a_flawed_retry_with_the_same_uuid_records_once(oil_article, clocked_in):
    from tests.conftest import new_uuid

    key = new_uuid()
    kwargs = dict(
        article_id=oil_article.pk,
        qty=1,
        reason="ბოთლი გატეხილია",
        photo=photo(),
        source=FlawedSource.CUSTOMER_RETURN,
        client_uuid=key,
    )
    first = services.record_flawed(clocked_in, **kwargs)
    kwargs["photo"] = photo()
    second = services.record_flawed(clocked_in, **kwargs)

    assert first.pk == second.pk
    assert FlawedItem.objects.count() == 1


def test_br26_1c_is_told_when_the_bottle_reaches_the_shelf_not_the_counter(
    oil_article, clocked_in
):
    """Decided with the user.

    Telling 1C at the counter makes the unit orderable while it is still sitting
    there, and the picker sent to fetch it finds an empty shelf. So the event
    waits until somebody says the shelving is done.
    """
    from apps.picking import services as picking
    from apps.picking.models import ReturnReason, ReturnToShelfTask

    services.record_good_return(clocked_in, article_id=oil_article.pk, qty=3)

    # Nothing for 1C yet: the bottle is on the counter.
    assert not OutboxEvent.objects.filter(event_type="stock_return_good").exists()

    task = ReturnToShelfTask.objects.get(reason=ReturnReason.GOOD_RETURN)
    picking.complete_return_task(clocked_in, task.pk)

    event = OutboxEvent.objects.get(event_type="stock_return_good")
    assert event.payload["article"] == oil_article.article
    assert event.payload["brand"] == oil_article.brand, (
        "BR-90: 1C is told the brand too, and never our product key"
    )
    assert event.payload["quantity"] == 3

    # BR-64: completing it twice must not credit the stock twice.
    picking.complete_return_task(clocked_in, task.pk)
    assert OutboxEvent.objects.filter(event_type="stock_return_good").count() == 1


def test_a_task_from_1c_reducing_an_order_tells_1c_nothing(order, position, clocked_in):
    """Those units never left 1C's ledger, so there is nothing to give back.

    Only a customer's good return adds stock; the other three reasons are 1C
    changing an order it had already sent us.
    """
    from apps.picking import services as picking
    from apps.picking.models import ReturnReason, ReturnToShelfTask

    task = ReturnToShelfTask.objects.create(
        order=order,
        position=position,
        article=position.article,
        item_name=position.line_name,
        qty=2,
        reason=ReturnReason.QTY_REDUCED,
    )

    picking.complete_return_task(clocked_in, task.pk)

    assert not OutboxEvent.objects.filter(event_type="stock_return_good").exists()


# --------------------------------------------------------------------------
# Flawed goods
# --------------------------------------------------------------------------


def test_br29_a_flawed_record_requires_a_reason(oil_article, clocked_in):
    with pytest.raises(WmsError) as caught:
        services.record_flawed(
            clocked_in, article_id=oil_article.pk, qty=1, reason="  ",
            photo=photo(), source=FlawedSource.CUSTOMER_RETURN,
        )
    assert caught.value.code == "REASON_REQUIRED"


def test_br29_a_flawed_record_requires_a_photo(oil_article, clocked_in):
    with pytest.raises(WmsError) as caught:
        services.record_flawed(
            clocked_in, article_id=oil_article.pk, qty=1, reason="ბოთლი გატეხილია",
            photo=None, source=FlawedSource.CUSTOMER_RETURN,
        )
    assert caught.value.code == "PHOTO_REQUIRED"


def test_photos_are_resized_on_the_way_in(oil_article, clocked_in, settings):
    item = services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="ბოთლი გატეხილია",
        photo=photo(), source=FlawedSource.SHELF_FOUND,
    )

    from PIL import Image

    with Image.open(item.photo.path) as stored:
        assert max(stored.size) <= settings.PHOTO_MAX_EDGE_PX


def test_br27_a_flawed_customer_return_never_enters_sellable_stock(oil_article, clocked_in):
    services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="ბოთლი გატეხილია",
        photo=photo(), source=FlawedSource.CUSTOMER_RETURN,
    )
    # A flawed record is not a good return, and produces no return event.
    assert GoodReturn.objects.count() == 0
    assert OutboxEvent.objects.filter(event_type="stock_return_good").count() == 0


def test_br30_a_shelf_found_write_off_reduces_1c_stock(oil_article, clocked_in, manager):
    item = services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=2, reason="დაზიანებული თაროზე",
        photo=photo(), source=FlawedSource.SHELF_FOUND,
    )

    services.write_off(item.pk, "ჩამოწერილია", actor=manager)

    event = OutboxEvent.objects.get(event_type="stock_write_off")
    assert event.payload["article"] == oil_article.article
    assert event.payload["brand"] == oil_article.brand, (
        "BR-90: 1C is told the brand too, and never our product key"
    )
    assert event.payload["quantity"] == 2


def test_br30_a_customer_return_write_off_does_not(oil_article, clocked_in, manager):
    """It left stock when it sold, so deducting again would double-count."""
    item = services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="ბოთლი გატეხილია",
        photo=photo(), source=FlawedSource.CUSTOMER_RETURN,
    )

    services.write_off(item.pk, "ჩამოწერილია", actor=manager)

    assert OutboxEvent.objects.filter(event_type="stock_write_off").count() == 0
    item.refresh_from_db()
    assert item.status == FlawedStatus.WRITTEN_OFF  # still written off, just not signalled


def test_br56_a_write_off_carries_the_managers_comment(oil_article, clocked_in, manager):
    item = services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="დაზიანება",
        photo=photo(), source=FlawedSource.SHELF_FOUND,
    )

    with pytest.raises(WmsError) as caught:
        services.write_off(item.pk, "   ", actor=manager)

    assert caught.value.code == "COMMENT_REQUIRED"


def test_br56_the_check_constraint_backs_the_comment_requirement_up(
    oil_article, clocked_in
):
    item = services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="დაზიანება",
        photo=photo(), source=FlawedSource.SHELF_FOUND,
    )
    item.status = FlawedStatus.WRITTEN_OFF
    with pytest.raises(IntegrityError):
        item.save(update_fields=["status"])


def test_br56_write_off_is_the_only_way_to_dispose_of_a_flawed_item():
    """No vendor-return, repair, or discount-resale transition exists (D-12).

    `not_flawed` is not a disposal route and does not weaken the rule: it
    records that the report itself was mistaken, which D-12 never addressed.
    Nothing leaves the warehouse by that path, no stock moves, and 1C is told
    nothing — see `dismiss_flawed`. The list is pinned so that a fourth status
    has to be argued for here rather than added quietly.
    """
    assert set(FlawedStatus.values) == {"recorded", "written_off", "not_flawed"}
    assert not hasattr(services, "return_to_vendor")
    assert not hasattr(services, "repair")
    assert not hasattr(services, "resell_at_discount")


def test_writing_off_twice_is_refused(oil_article, clocked_in, manager):
    item = services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="დაზიანება",
        photo=photo(), source=FlawedSource.SHELF_FOUND,
    )
    services.write_off(item.pk, "ჩამოწერილია", actor=manager)

    with pytest.raises(WmsError) as caught:
        services.write_off(item.pk, "ისევ", actor=manager)
    assert caught.value.code == "ALREADY_WRITTEN_OFF"


# --------------------------------------------------------------------------
# Photo retention
# --------------------------------------------------------------------------


def test_br79_photos_are_purged_after_two_weeks_but_the_record_survives(
    oil_article, clocked_in
):
    item = services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="დაზიანება",
        photo=photo(), source=FlawedSource.SHELF_FOUND,
    )
    path = item.photo.path
    # Backdate past the retention window.
    FlawedItem.objects.filter(pk=item.pk).update(reported_at=now() - timedelta(days=15))

    purged = services.purge_photos()

    assert purged == 1
    item.refresh_from_db()
    assert not item.photo
    assert item.photo_deleted_at is not None
    assert item.photo_available is False
    # The record outlives the photo.
    assert item.reason == "დაზიანება"
    import os

    assert not os.path.exists(path)


def test_br79_a_recent_photo_is_left_alone(oil_article, clocked_in):
    services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="დაზიანება",
        photo=photo(), source=FlawedSource.SHELF_FOUND,
    )
    assert services.purge_photos() == 0


def test_br79_purge_is_idempotent(oil_article, clocked_in):
    item = services.record_flawed(
        clocked_in, article_id=oil_article.pk, qty=1, reason="დაზიანება",
        photo=photo(), source=FlawedSource.SHELF_FOUND,
    )
    FlawedItem.objects.filter(pk=item.pk).update(reported_at=now() - timedelta(days=15))

    assert services.purge_photos() == 1
    assert services.purge_photos() == 0  # safe to run twice


# --------------------------------------------------------------------------
# Rules and defects found during the live debug pass
# --------------------------------------------------------------------------


def test_br57_a_manager_writes_off_a_flawed_item_found_on_the_shelf(
    oil_article, clocked_in, manager
):
    """BR-57: the shelf-found path is the one that costs real stock.

    A unit found damaged on the shelf was still being counted as sellable, so
    writing it off must reach 1C. BR-30 draws the line; this asserts the whole
    journey a manager actually walks: reported by a picker, sitting in the
    register, then written off with a comment.
    """
    item = services.record_flawed(
        clocked_in,
        article_id=oil_article.pk,
        qty=2,
        reason="დაჟანგული",
        photo=photo(),
        source=FlawedSource.SHELF_FOUND,
    )
    assert item.status == FlawedStatus.RECORDED

    written = services.write_off(item.pk, "ჩამოწერილია", actor=manager)

    assert written.status == FlawedStatus.WRITTEN_OFF
    assert written.written_off_at is not None
    assert written.manager_comment == "ჩამოწერილია"
    event = OutboxEvent.objects.get(event_type="stock_write_off")
    assert event.payload["article"] == oil_article.article
    assert event.payload["brand"] == oil_article.brand, (
        "BR-90: 1C is told the brand too, and never our product key"
    )
    assert event.payload["quantity"] == 2


def test_a_photo_is_stored_under_a_uuid_not_the_uploaded_name(oil_article, clocked_in):
    """Doc 02 §5.8 names photos `<uuid>.jpg`.

    Django's storage otherwise keeps the uploaded filename and disambiguates
    collisions with a random suffix, so every file landed as `damage.jpg`,
    `damage_a1b2c3.jpg`, and so on — guessable, and dependent on that fallback
    for uniqueness.
    """
    import re
    import uuid as uuid_module

    item = services.record_flawed(
        clocked_in,
        article_id=oil_article.pk,
        qty=1,
        reason="ბოთლი გატეხილია",
        photo=photo(),
        source=FlawedSource.CUSTOMER_RETURN,
    )

    assert re.match(r"^photos/\d{4}/\d{2}/", item.photo.name), item.photo.name
    stem = item.photo.name.rsplit("/", 1)[-1].removesuffix(".jpg")
    uuid_module.UUID(stem)  # raises unless it really is a UUID
    assert "damage" not in item.photo.name


def test_a_photo_is_resized_on_the_way_in(oil_article, clocked_in):
    """Doc 02 §5.8: 1600 px on the long edge, so the BR-79 purge reclaims real disk."""
    from PIL import Image

    item = services.record_flawed(
        clocked_in,
        article_id=oil_article.pk,
        qty=1,
        reason="დაზიანება",
        photo=photo(),  # 2000x1200 on the way in
        source=FlawedSource.CUSTOMER_RETURN,
    )

    with Image.open(item.photo.path) as stored:
        assert max(stored.size) == 1600
        assert stored.size == (1600, 960)  # aspect ratio preserved


@pytest.fixture
def reported_flawed(oils_picker, oil_article):
    """One item a picker reported as damaged, awaiting a manager's decision.

    Reported through the service so BR-29's photo and reason really exist —
    building the row directly would skip the rules the register depends on.
    """
    return services.record_flawed(
        oils_picker,
        article_id=oil_article.pk,
        qty=1,
        reason="ბოთლი გატეხილია",
        photo=photo(),
        source=FlawedSource.SHELF_FOUND,
    )


# --------------------------------------------------------------------------
# A mistaken report — added 22 August 2026
#
# D-12 rules out every *disposal* route other than write-off. It says nothing
# about a picker being wrong, and bad warehouse lighting will produce those.
# --------------------------------------------------------------------------


def test_a_manager_can_record_that_an_item_was_not_damaged(manager, reported_flawed):
    """Without this the only ways to clear a mistaken report are to write off
    good stock or to leave it in the register for ever."""
    item = services.dismiss_flawed(reported_flawed.pk, "შევამოწმე, ვარგისია", actor=manager)

    assert item.status == FlawedStatus.NOT_FLAWED
    assert item.manager_comment == "შევამოწმე, ვარგისია"
    assert item.dismissed_by == manager
    assert item.dismissed_at is not None


def test_dismissing_requires_a_comment(manager, reported_flawed):
    """Once the item leaves the register the comment is the only surviving
    record of the decision. Enforced by a check constraint as well."""
    with pytest.raises(WmsError) as caught:
        services.dismiss_flawed(reported_flawed.pk, "   ", actor=manager)

    assert caught.value.code == "COMMENT_REQUIRED"


def test_dismissing_tells_1c_nothing_and_moves_no_stock(manager, reported_flawed):
    """BR-30's deduction happens on *write-off*, not on the report. An item that
    was never written off has nothing to give back, so there is no event — and
    inventing one would deduct stock in the wrong direction."""
    before = OutboxEvent.objects.count()

    services.dismiss_flawed(reported_flawed.pk, "ვარგისია", actor=manager)

    assert OutboxEvent.objects.count() == before


def test_a_written_off_item_cannot_be_dismissed(manager, reported_flawed):
    """BR-56 is terminal and 1C has already been told. Undoing it here would
    leave the two systems disagreeing with nothing recording why."""
    services.write_off(reported_flawed.pk, "ჩამოიწერა", actor=manager)

    with pytest.raises(WmsError) as caught:
        services.dismiss_flawed(reported_flawed.pk, "ვარგისია", actor=manager)

    assert caught.value.code == "ALREADY_WRITTEN_OFF"


def test_a_dismissed_item_cannot_then_be_written_off(manager, reported_flawed):
    """Writing it off now would deduct stock a manager has explicitly called
    sellable."""
    services.dismiss_flawed(reported_flawed.pk, "ვარგისია", actor=manager)

    with pytest.raises(WmsError) as caught:
        services.write_off(reported_flawed.pk, "ჩამოიწერა", actor=manager)

    assert caught.value.code == "ALREADY_DISMISSED"


def test_dismissing_twice_is_refused(manager, reported_flawed):
    services.dismiss_flawed(reported_flawed.pk, "ვარგისია", actor=manager)

    with pytest.raises(WmsError) as caught:
        services.dismiss_flawed(reported_flawed.pk, "ისევ ვარგისია", actor=manager)

    assert caught.value.code == "ALREADY_DISMISSED"


def test_br31_the_dismissal_is_audited(manager, reported_flawed):
    """Every status change records who and when."""
    services.dismiss_flawed(reported_flawed.pk, "ვარგისია", actor=manager)

    entry = AuditLog.objects.filter(entity_type="flawed_item").order_by("-at").first()

    assert entry.action == "dismissed"
    assert entry.actor_id == manager.pk


def test_a_dismissal_never_looks_like_a_write_off(manager, reported_flawed):
    """The two decisions have their own stamps. Sharing them would make an audit
    read as though somebody wrote off stock they did not."""
    item = services.dismiss_flawed(reported_flawed.pk, "ვარგისია", actor=manager)

    assert item.written_off_at is None
    assert item.written_off_by is None


# --------------------------------------------------------------------------
# BR-93 — a cleared report still has to get back on a shelf
#
# Raised by the user on 3 September 2026, and it starts from a fact about the
# floor: **reporting damage means picking the unit up.** The picker carries it
# to wherever damaged goods are kept. So a manager clearing the report was only
# clearing a screen — the unit stayed there, sellable and counted by nobody.
# --------------------------------------------------------------------------


@pytest.fixture
def reported_flawed_return(oils_picker, oil_article):
    """The same report, from the other source (BR-30).

    Separate from `reported_flawed` because the source is what decides whether
    clearing it credits 1C, so a test that used one fixture for both would be
    asserting nothing about the rule.
    """
    return services.record_flawed(
        oils_picker,
        article_id=oil_article.pk,
        qty=2,
        reason="სახურავი დაზიანებულია",
        photo=photo(),
        source=FlawedSource.CUSTOMER_RETURN,
    )


def test_br93_clearing_a_report_raises_a_task_to_put_the_unit_back(
    manager, reported_flawed
):
    """The picker took it off the shelf. Something has to carry it back."""
    from apps.picking.models import ReturnReason, ReturnTaskStatus, ReturnToShelfTask

    services.dismiss_flawed(reported_flawed.pk, "შევამოწმე, ვარგისია", actor=manager)

    task = ReturnToShelfTask.objects.get()
    assert task.reason == ReturnReason.NOT_FLAWED_SHELF
    assert task.article_id == reported_flawed.article_id
    assert task.qty == reported_flawed.qty
    assert task.status == ReturnTaskStatus.PENDING
    # No order behind it, from either source. Reading through that null is what
    # took the whole list down once already.
    assert task.order_id is None


def test_br93_a_write_off_raises_no_task(manager, reported_flawed):
    """The other outcome. A written-off unit is not going back on a shelf, and a
    task saying otherwise would send a picker to shelve stock 1C has just been
    told to deduct."""
    from apps.picking.models import ReturnToShelfTask

    services.write_off(reported_flawed.pk, "ჩამოიწერა", actor=manager)

    assert not ReturnToShelfTask.objects.exists()


def test_br93_a_cleared_customer_return_credits_1c_once_it_is_shelved(
    manager, oils_picker, reported_flawed_return
):
    """BR-26's reasoning, reached by a different route.

    The unit left 1C's ledger when it sold, and the picker called it damaged so
    no good return was ever recorded. Clearing the report makes it sellable
    stock 1C does not know it has.
    """
    from apps.picking import services as picking_services
    from apps.picking.models import ReturnReason, ReturnToShelfTask

    services.dismiss_flawed(reported_flawed_return.pk, "ვარგისია", actor=manager)
    task = ReturnToShelfTask.objects.get()
    assert task.reason == ReturnReason.NOT_FLAWED_RETURN

    picking_services.complete_return_task(oils_picker, task.pk)

    event = OutboxEvent.objects.get(event_type="stock_return_good")
    assert event.payload["quantity"] == 2


def test_br93_nothing_is_credited_while_it_is_still_in_the_corner(
    manager, reported_flawed_return
):
    """Same trade as BR-26 makes at the counter: telling 1C at the moment of the
    decision makes the unit orderable while it is still in the damaged-goods
    corner, and the picker sent to fetch it finds nothing there."""
    before = OutboxEvent.objects.count()

    services.dismiss_flawed(reported_flawed_return.pk, "ვარგისია", actor=manager)

    assert OutboxEvent.objects.count() == before


def test_br93_a_cleared_shelf_found_unit_credits_1c_nothing_ever(
    manager, oils_picker, reported_flawed
):
    """BR-57 is why. The deduction happens on write-off, and this unit was never
    written off — so it never left 1C's count and there is nothing to give back.
    Crediting it here would invent stock out of a manager's correction."""
    services.dismiss_flawed(reported_flawed.pk, "ვარგისია", actor=manager)

    from apps.picking import services as picking_services
    from apps.picking.models import ReturnToShelfTask

    before = OutboxEvent.objects.count()
    picking_services.complete_return_task(oils_picker, ReturnToShelfTask.objects.get().pk)

    assert OutboxEvent.objects.count() == before


def test_br93_the_task_records_which_report_it_came_from(manager, reported_flawed):
    """The task carries no foreign key to the register — `picking` would then
    have to read `returns`, and `returns` already imports `picking.models`. The
    audit log is the link, so it has to actually be written."""
    from apps.picking.models import ReturnToShelfTask

    services.dismiss_flawed(reported_flawed.pk, "ვარგისია", actor=manager)

    task = ReturnToShelfTask.objects.get()
    entry = AuditLog.objects.get(entity_type="return_to_shelf", entity_id=task.pk)
    assert entry.action == "created"
    assert entry.actor_id == manager.pk
    assert entry.detail["flawedItem"] == reported_flawed.pk


def test_the_return_to_shelf_list_survives_a_task_with_no_order(
    api, oil_article, clocked_in
):
    """A good return has no order behind it, and reading through the null would
    take the whole list down — not just that row.

    Found by the union guard: adding `good_return` to the reason enum broke the
    frontend build, and looking at why turned this up.
    """
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")
    api.post("/api/shifts/clock-in")

    services.record_good_return(clocked_in, article_id=oil_article.pk, qty=2)

    response = api.get("/api/return-to-shelf")

    assert response.status_code == 200
    rows = response.json()["tasks"]
    assert len(rows) == 1
    assert rows[0]["orderNumber"] is None
    assert rows[0]["reason"] == "good_return"
    assert rows[0]["qty"] == 2
