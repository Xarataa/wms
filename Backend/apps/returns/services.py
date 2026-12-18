"""Returns and flawed goods. BR-25 to BR-30, BR-56, BR-57, BR-79.

Business rules live here and nowhere else (doc 02 §4).
"""

from __future__ import annotations

import io
import logging
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction

from apps.catalog import services as catalog_services
from apps.catalog.models import Article, Barcode
from apps.common import audit
from apps.common.errors import WmsError
from apps.common.timeutils import now
from apps.integration import services as integration
from apps.notifications import services as notify
from apps.notifications.models import NotificationType

# `picking.models` only, never `picking.services` — the same one-directional,
# data-carrying edge `orders` already has. `picking` imports nothing from here.
from apps.picking.models import ReturnReason, ReturnToShelfTask
from apps.returns.models import FlawedItem, FlawedSource, FlawedStatus, GoodReturn

logger = logging.getLogger("wms.returns")


# --------------------------------------------------------------------------
# Identify — BR-25
# --------------------------------------------------------------------------


def identify(barcode: str) -> dict:
    """BR-25: a return scan needs no original order reference.

    The scan alone identifies the product, which is the whole point: a customer
    walks in with a bottle and nobody goes looking for the paperwork.
    """
    # BR-37: a returned bottle need not be on any order, so its code may never
    # have been asked for. One lookup in 1C the first time; the copy after that.
    integration.ensure_barcode_known(barcode)
    try:
        code = Barcode.objects.select_related("article").get(pk=barcode)
    except Barcode.DoesNotExist:
        raise WmsError("UNKNOWN_BARCODE", {"barcode": barcode}) from None
    return _product(code.article, multiplier=code.multiplier)


def _product(article: Article, *, multiplier: int) -> dict:
    """One product, in the one shape the returns screen holds.

    **`article` is the part number and `brand` is separate** (BR-90): the two
    together are the key, and `MOBIL~151776` in a field named `article` is a
    database join where a part number belongs — the leak four endpoints shipped
    once already.

    `brand` was documented in doc 04 §3 from the start and never sent. It
    matters more now than it did: a picker choosing a product **by name** has
    only what is on this card to tell two brands stamping the same part number
    apart, where a scan had the barcode to decide it for them.
    """
    return {
        # What the client sends back when it records the return. The product is
        # brand *and* article (BR-90), so neither half identifies it alone and
        # the joined key is what the write endpoints take.
        "key": article.pk,
        "brand": article.brand,
        # The part number, for a person to read. **This field used to carry the
        # key**, so the picker's own returns screen printed `MOBIL~151776` where
        # a part number belongs — the same leak doc 06 §1 records being fixed on
        # four other endpoints, on the one they missed. It went unnoticed
        # because the screen both displayed this field and posted it back, so
        # splitting it looked like extra work rather than a fix.
        "article": article.article,
        "itemName": article.name,
        "multiplier": multiplier,
        "department": article.department,
    }


# --------------------------------------------------------------------------
# Identify by name — BR-25, BR-94
# --------------------------------------------------------------------------


def search_by_name(query: str, *, limit: int = 25) -> dict:
    """BR-94: the product a picker names, for goods that carry no barcode.

    **Not every product has one, and never will.** Accumulators arrive unlabelled
    — the warehouse will print its own QR codes for them eventually (BR-69), and
    "eventually" is not a plan for a customer standing at the counter with a
    battery. `BR-61` refuses to let a barcodeless product be *picked*, which is
    right: picking is a promise that the box in the hand is the box on the
    order, and only a scan can keep it. Taking something **back** promises
    nothing about stock going out, so the same refusal there just means the
    return goes unrecorded.

    **The picker chooses from what the catalogue holds; they never type a name
    into the record.** That is the whole point of a search rather than a text
    box — a free-typed "accumulator" is a row no report can add up and no
    manager can trace to a product. The name in the record is the catalogue's
    name, exactly as a scan would have written it.

    **Nothing is filtered out, deliberately.** Not products without barcodes —
    they are the reason this exists. Not discontinued ones either: a customer
    can hand back something 1C stopped selling last year, and a warehouse that
    cannot record it has lost the unit rather than avoided the problem.

    `total` beside a capped page, so a picker who has typed too little is told
    to keep typing rather than shown 25 rows and left to guess whether the one
    they want is among them.
    """
    query = (query or "").strip()
    # An unfiltered catalogue is not an answer to an empty box; it is a list of
    # every product in the warehouse, and the first row of it is one tap away
    # from being recorded as a return.
    if not query:
        return {"total": 0, "items": []}

    matches = catalog_services.match_words(Article.objects.all(), query).order_by(
        "name", "brand"
    )
    total = matches.count()
    return {
        "total": total,
        # No pack size to read without a barcode, so one unit per item and the
        # picker adjusts. A scan defaults to the pack it scanned (BR-58); here
        # there is nothing to default from, and guessing a pack size is how a
        # single battery is recorded as twelve.
        "items": [_product(article, multiplier=1) for article in matches[:limit]],
    }


# --------------------------------------------------------------------------
# Good returns — BR-26
# --------------------------------------------------------------------------


def _as_uuid(value) -> uuid.UUID | None:
    if value in (None, ""):
        return None
    return uuid.UUID(str(value))


def record_good_return(
    user,
    *,
    article_id: str,
    qty: int,
    customer_name: str = "",
    notes: str = "",
    client_uuid: str | uuid.UUID | None = None,
) -> GoodReturn:
    """BR-26: back on the shelf, and 1C is told so its ledger stays right."""

    if qty < 1:
        raise WmsError("VALIDATION_ERROR", {"fields": {"qty": qty}})

    key = _as_uuid(client_uuid)
    if key is not None:
        previous = GoodReturn.objects.filter(client_uuid=key).first()
        if previous is not None:
            return previous

    try:
        return _write_good_return(
            user,
            article_id=article_id,
            qty=qty,
            customer_name=customer_name,
            notes=notes,
            key=key,
        )
    except IntegrityError:
        # Same race as a scan: two requests with one id both miss the pre-check.
        # Re-read only after the write transaction has rolled back.
        previous = GoodReturn.objects.filter(client_uuid=key).first() if key else None
        if previous is None:
            raise
        logger.info("good_return_replayed_after_race uuid=%s", key)
        return previous


@transaction.atomic
def _write_good_return(
    user, *, article_id: str, qty: int, customer_name: str, notes: str, key: uuid.UUID | None
) -> GoodReturn:
    article = Article.objects.filter(pk=article_id).first()
    if article is None:
        # The article id comes from the client, so an unknown one is an ordinary
        # rejection rather than a server fault.
        raise WmsError("NOT_FOUND", {"article": article_id})
    good_return = GoodReturn.objects.create(
        article=article,
        item_name=article.name,
        qty=qty,
        user=user,
        customer_name=customer_name or None,
        notes=notes or None,
        client_uuid=key,
    )
    audit.record(
        "good_return", good_return.pk, "recorded", actor=user, detail={"qty": qty}
    )

    # BR-26 has two halves and only one of them is a record. The bottle is on a
    # counter and somebody has to carry it to a shelf, so raising a task is what
    # makes that visible and closeable by anybody (BR-49) rather than depending
    # on the person who took it remembering.
    #
    # **1C is told when it is shelved, not now.** Decided with the user: telling
    # 1C immediately makes the unit available to be ordered while it is still on
    # the counter, and the picker sent to fetch it finds nothing there. See
    # `picking.services.complete_return_task`.
    task = ReturnToShelfTask.objects.create(
        order=None,  # a customer return has no order behind it
        position=None,
        article=article,
        item_name=article.name,
        qty=qty,
        reason=ReturnReason.GOOD_RETURN,
    )
    audit.record(
        "return_to_shelf",
        task.pk,
        "created",
        actor=user,
        detail={"article": article.pk, "qty": qty, "reason": ReturnReason.GOOD_RETURN},
    )
    return good_return


# --------------------------------------------------------------------------
# Flawed goods — BR-27, BR-29, BR-30
# --------------------------------------------------------------------------


def _photo_filename() -> str:
    """Doc 02 §5.8 names photos `<uuid>.jpg`.

    Django's storage would otherwise keep the uploaded name and disambiguate
    collisions with a random suffix, so every file was landing as `photo.jpg`,
    `photo_a1b2c3.jpg`, and so on. A UUID keeps names unguessable and collision
    free without depending on that fallback.
    """
    return f"{uuid.uuid4()}.jpg"


def _process_photo(upload) -> ContentFile:
    """Doc 02 §5.8: 1600 px on the long edge, JPEG quality 80, about 200 KB.

    Resizing happens on the way in rather than on the way out, so the 14-day
    purge (BR-79) reclaims real disk and no request pays for a resize.
    """
    from PIL import Image

    if upload.size > settings.PHOTO_MAX_BYTES:
        raise WmsError("VALIDATION_ERROR", {"fields": {"photo": "too large"}})

    # Named rather than left to raise. The serializer has already checked the
    # file decodes, so reaching here means something the header did not admit to
    # — a truncated upload, or an image whose declared dimensions are small and
    # whose contents are not, which Pillow refuses as a decompression bomb. Both
    # used to leave as an unenvelope 500, and a 500 on this path is read by the
    # picker's app as a network fault and retried forever.
    try:
        image = Image.open(upload)
        image = image.convert("RGB")
        image.thumbnail((settings.PHOTO_MAX_EDGE_PX, settings.PHOTO_MAX_EDGE_PX))
    except Exception as exc:  # noqa: BLE001 — every decode failure means the same thing here
        logger.warning("photo_unreadable error=%s", exc)
        raise WmsError("VALIDATION_ERROR", {"fields": {"photo": "not a readable image"}}) from exc

    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=settings.PHOTO_JPEG_QUALITY, optimize=True)
    return ContentFile(buffer.getvalue(), name=_photo_filename())


def record_flawed(
    user,
    *,
    article_id: str,
    qty: int,
    reason: str,
    photo,
    source: str,
    client_uuid: str | uuid.UUID | None = None,
) -> FlawedItem:
    """BR-29: every flawed record requires a defect reason **and** a photo.

    BR-30 rides on `source`, and it decides whether stock is affected later: a
    `shelf_found` unit counted as sellable, so its write-off is signalled to 1C;
    a `customer_return` unit left stock when it sold, so nothing is deducted.
    """

    if not (reason or "").strip():
        raise WmsError("REASON_REQUIRED")
    if photo is None:
        raise WmsError("PHOTO_REQUIRED")
    if source not in FlawedSource.values:
        raise WmsError("VALIDATION_ERROR", {"fields": {"source": source}})
    if qty < 1:
        raise WmsError("VALIDATION_ERROR", {"fields": {"qty": qty}})

    key = _as_uuid(client_uuid)
    if key is not None:
        previous = FlawedItem.objects.filter(client_uuid=key).first()
        if previous is not None:
            return previous

    try:
        return _write_flawed(
            user,
            article_id=article_id,
            qty=qty,
            reason=reason,
            photo=photo,
            source=source,
            key=key,
        )
    except IntegrityError:
        previous = FlawedItem.objects.filter(client_uuid=key).first() if key else None
        if previous is None:
            raise
        logger.info("flawed_replayed_after_race uuid=%s", key)
        return previous


@transaction.atomic
def _write_flawed(
    user, *, article_id: str, qty: int, reason: str, photo, source: str, key: uuid.UUID | None
) -> FlawedItem:
    article = Article.objects.filter(pk=article_id).first()
    if article is None:
        raise WmsError("NOT_FOUND", {"article": article_id})
    item = FlawedItem(
        article=article,
        item_name=article.name,
        source=source,
        qty=qty,
        reason=reason.strip(),
        reported_by=user,
        client_uuid=key,
    )
    item.photo.save(_photo_filename(), _process_photo(photo), save=False)
    item.save()

    audit.record(
        "flawed_item", item.pk, "reported", actor=user, detail={"source": source, "qty": qty}
    )
    # BR-76: managers receive push for flawed items.
    notify.notify_managers(
        type=NotificationType.FLAWED_REPORTED,
        title="დაზიანებული საქონელი",
        body=f"{article.name} — {user.full_name}",
    )
    return item


@transaction.atomic
def write_off(item_id: int, comment: str, *, actor) -> FlawedItem:
    """BR-56: write-off is terminal, and it carries the manager's comment.

    No vendor-return, repair, or discount-resale transition exists (D-12). The
    register plus the comment is the entire process.
    """

    if not (comment or "").strip():
        raise WmsError("COMMENT_REQUIRED")

    item = FlawedItem.objects.select_related("article").get(pk=item_id)
    if item.status == FlawedStatus.WRITTEN_OFF:
        raise WmsError("ALREADY_WRITTEN_OFF")
    # Already judged undamaged. Writing it off now would deduct stock that a
    # manager has explicitly said is sellable.
    if item.status == FlawedStatus.NOT_FLAWED:
        raise WmsError("ALREADY_DISMISSED")

    item.manager_comment = comment.strip()
    item.status = FlawedStatus.WRITTEN_OFF
    item.written_off_at = now()
    item.written_off_by = actor
    item.save(
        update_fields=["manager_comment", "status", "written_off_at", "written_off_by"]
    )

    # BR-57: only a shelf-found write-off produces an event. `enqueue_write_off`
    # makes that call, so the rule sits in one place rather than two.
    integration.enqueue_write_off(item)
    audit.record("flawed_item", item.pk, "written_off", actor=actor)
    return item


@transaction.atomic
def dismiss_flawed(item_id: int, comment: str, *, actor) -> FlawedItem:
    """A manager looked at it and found nothing wrong.

    D-12 rules out every *disposal* route other than write-off — vendor return,
    repair, discount resale. It says nothing about a report that was simply
    mistaken, and those will happen: warehouse lighting, a scuff that looks like
    a crack, a picker in a hurry. Without this the only ways to clear one are to
    write off good stock or to leave it in the register for ever, and both
    corrupt the register in different directions.

    **The unit is not where it belongs, and BR-93 is that half.** The picker who
    reported it took it off the shelf — that is what reporting one means — so
    clearing the register leaves a sellable unit standing wherever damaged goods
    are kept, counted by nobody. A return-to-shelf task is what makes it
    somebody's job, closeable by any picker (BR-49) and needing no scan (BR-19),
    exactly as a good return raises one.

    **What 1C is told depends on the source, and it is decided here.** A cleared
    *customer return* is stock 1C does not know it has — it left the ledger when
    it sold — so shelving it credits 1C as a good return does (BR-26). A cleared
    *shelf-found* unit never left 1C's count: BR-30's deduction happens on
    *write-off*, and this item was never written off, so there is nothing to
    give back. The two reasons carry that decision to
    `picking.services.complete_return_task`, which is where the shelving
    actually happens and where the source is no longer visible.

    **Nothing is credited now.** Same reason as BR-26: telling 1C at the moment
    of the decision would make the unit orderable while it is still in the
    damaged-goods corner, and the picker sent to fetch it finds nothing there.

    A written-off item cannot be dismissed. BR-56 makes that terminal, 1C has
    already been told, and undoing it here would leave the two systems
    disagreeing with nothing recording why.
    """
    if not (comment or "").strip():
        raise WmsError("COMMENT_REQUIRED")

    item = FlawedItem.objects.select_related("article").get(pk=item_id)
    if item.status == FlawedStatus.WRITTEN_OFF:
        raise WmsError("ALREADY_WRITTEN_OFF")
    if item.status == FlawedStatus.NOT_FLAWED:
        raise WmsError("ALREADY_DISMISSED")

    item.manager_comment = comment.strip()
    item.status = FlawedStatus.NOT_FLAWED
    item.dismissed_at = now()
    item.dismissed_by = actor
    item.save(update_fields=["manager_comment", "status", "dismissed_at", "dismissed_by"])

    audit.record("flawed_item", item.pk, "dismissed", actor=actor)

    # BR-93. The reason is the source, translated into what shelving it means
    # for 1C — see the docstring, and `ReturnReason` for why the decision cannot
    # be deferred to the picker's tap.
    reason = (
        ReturnReason.NOT_FLAWED_RETURN
        if item.source == FlawedSource.CUSTOMER_RETURN
        else ReturnReason.NOT_FLAWED_SHELF
    )
    task = ReturnToShelfTask.objects.create(
        order=None,  # a flawed report has no order behind it, from either source
        position=None,
        article=item.article,
        item_name=item.item_name,
        qty=item.qty,
        reason=reason,
    )
    # `flawedItem` is the only link between the two records. The task carries no
    # foreign key to the register, deliberately: `picking` would then have to
    # read `returns`, and `returns` already imports `picking.models`.
    audit.record(
        "return_to_shelf",
        task.pk,
        "created",
        actor=actor,
        detail={
            "article": item.article_id,
            "qty": item.qty,
            "reason": reason,
            "flawedItem": item.pk,
        },
    )
    return item


def purge_photos(older_than_days: int | None = None) -> int:
    """BR-79: photos stay two weeks from capture, then delete automatically.

    Deletes the file, clears the path, and stamps `photo_deleted_at`. **The
    record outlives the photo** — the register still shows what was written off
    and why, forever.
    """
    from datetime import timedelta

    days = older_than_days if older_than_days is not None else settings.PHOTO_RETENTION_DAYS
    cutoff = now() - timedelta(days=days)

    purged = 0
    stale = FlawedItem.objects.filter(
        reported_at__lt=cutoff, photo_deleted_at__isnull=True
    ).exclude(photo="")
    for item in stale:
        if item.photo:
            item.photo.delete(save=False)
        item.photo = None
        item.photo_deleted_at = now()
        item.save(update_fields=["photo", "photo_deleted_at"])
        purged += 1

    if purged:
        logger.info("photos_purged count=%d cutoff=%s", purged, cutoff.isoformat())
    return purged
