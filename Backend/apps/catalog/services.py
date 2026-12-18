"""Catalog rules. BR-36, BR-37, BR-46, BR-59, BR-60, BR-61, BR-69, BR-80,
BR-90, BR-91.

Business rules live here and nowhere else (doc 02 §4).
"""

from __future__ import annotations

import logging
from itertools import groupby

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q

from apps.catalog.models import (
    Article,
    Barcode,
    BarcodeSource,
    Department,
    brand_from_name,
    normalise_brand,
    product_key,
)
from apps.common import audit
from apps.common.errors import WmsError

logger = logging.getLogger("wms.catalog")

# What `export_catalog` writes between codes in one cell. A named constant
# because doc 06 §11 asks for one: the space after the comma is what stops a
# long cell from being unreadable.
BARCODE_CELL_JOIN = ", "


# --------------------------------------------------------------------------
# Articles — BR-36, BR-59, BR-60
# --------------------------------------------------------------------------


def brand_for(product) -> str:
    """BR-91: the brand 1C sent, or the one in the first segment of the name.

    A discrete `brand` is preferred whenever it arrives, because it is exact
    where the other is parsed — see doc 01 `Q-7`. Today 1C sends none, so in
    practice this reads the name every time.
    """
    sent = getattr(product, "brand", None)
    if sent:
        return normalise_brand(sent)
    return brand_from_name(product.name)


def resolve_product(article: str, name: str, brand: str | None = None) -> tuple[str, str]:
    """BR-91: which product does this order line mean? Returns `(key, brand)`.

    1C sends no brand, so the brand comes from the first segment of the name
    (`JAPKO - ფილტრი ზეთის`). Six of six sampled documents keep that convention,
    and a real one shows why only the **first** segment may be read:
    `JAPKO - ფილტრი ჰაერის - HYUNDAI SONATA 2014+ KIA OPTIMA 2015+ 2.4` names
    three manufacturers and belongs to the first of them.

    **A stated brand always decides**, whether or not the article is shared. The
    line named a manufacturer; there is nothing to weigh. If that pair is new it
    is a new product, which is ordinary — two brands sharing a part number means
    a third can too, and the new row lands on the review list with no barcodes,
    where BR-61 stops it being picked until somebody catalogues it.

    **A name with no brand in it** is the only interesting case, and what it
    means depends entirely on how many products already carry the article:

    - **one** — that one. The article is unambiguous here, so the name never
      needed reading. This is the common case and it costs one indexed lookup.
    - **none** — a genuinely new product whose name does not state a maker.
      Recorded with an empty brand, and visible on the review list.
    - **two or more** — the unanswerable one. The line names a part number two
      manufacturers use and does not say which. It is recorded under an empty
      brand, which carries **no barcodes**, so `BR-61` blocks the position at
      claim time and tells the manager when the order arrives. The manager then
      says which product it is with the `BR-89` link, and the position becomes
      pickable through the real product's codes.

    **That last case deliberately adds no new gate.** The first design had it
    block a position on its own and a manager answer through a new endpoint —
    a second stateful gate in a pipeline that already has one. Doc 06 §11 is
    blunt about that, and three scanner defects came out of a second copy of
    BR-72. BR-61 and BR-89 already do exactly this job, together, and they are
    already tested.

    Note what is *not* here: a case for "the brand names none of the existing
    candidates". It cannot arise — a stated brand decides, so there is nothing
    left to fail. A reason that can never fire is worse than no reason.
    """
    stated = normalise_brand(brand) if brand else brand_from_name(name)
    if stated:
        return product_key(stated, article), stated

    # Two rows is all it takes to tell "one" from "more than one", and the
    # article index makes it a lookup rather than a scan.
    existing = list(Article.objects.filter(article=article).values_list("pk", "brand")[:2])
    if len(existing) == 1:
        return existing[0]
    return product_key("", article), ""


def upsert_article(product, *, actor=None) -> tuple[Article, bool]:
    """Take what 1C owns and leave alone what the WMS owns.

    1C supplies article, name, unit, and price (BR-59). The department and the
    barcodes are the WMS's own records (BR-46), so an update from 1C must never
    touch `department` or clear `department_reviewed` — that would silently
    undo a manager's review.

    **Keyed on brand and article** (BR-90). Keyed on the article alone, the
    second manufacturer to arrive with a shared part number did not create a
    row — it overwrote the first one's name and price, and both products'
    barcodes ended up on it.

    **The brand is never updated from 1C**, only set when the row is created.
    A reformatted name would otherwise move an established product to a new key,
    orphaning its barcodes and its department review — the renumbering disaster
    of BR-89, triggered by an edited space.

    **A field arriving as `None` is left alone**, and that is load-bearing
    rather than defensive. It is how a message says nothing about a field
    instead of asserting a default for it. `is_discontinued` was declared as a
    plain `bool`, so every payload that had no opinion — an order line, a price
    update — arrived carrying `False` and quietly put a discontinued product
    back on sale.
    """
    key, brand = resolve_product(product.article, product.name, brand_for(product))
    article, created = Article.objects.get_or_create(
        key=key,
        defaults={
            "brand": brand,
            "article": product.article,
            "name": product.name,
            "unit": product.unit,
            "unit_price": product.unit_price,
            # BR-36: an unmapped article defaults to parts and lands on the
            # manager's review list until a human confirms it.
            "department": Department.PARTS,
            "department_reviewed": False,
            # A product the WMS has never seen can still arrive discontinued —
            # 1C retiring something this warehouse never had an order for.
            # `None` means the message stated nothing, and a product nobody has
            # said anything about is on sale.
            "is_discontinued": bool(product.is_discontinued),
        },
    )
    if created:
        audit.record("article", article.pk, "created", actor=actor, detail={"source": "1c"})
        return article, True

    changed = []
    for field, value in (
        ("name", product.name),
        ("unit", product.unit),
        ("unit_price", product.unit_price),
        ("is_discontinued", product.is_discontinued),
    ):
        if value is not None and getattr(article, field) != value:
            setattr(article, field, value)
            changed.append(field)
    if changed:
        article.save(update_fields=changed)
        audit.record("article", article.pk, "updated", actor=actor, detail={"fields": changed})
    return article, False


def set_department(key: str, department: str, *, actor) -> Article:
    """BR-36: the manager confirms the mapping, which clears it off the review list."""
    if department not in Department.values:
        raise WmsError("VALIDATION_ERROR", {"fields": {"department": department}})
    article = Article.objects.filter(pk=key).first()
    if article is None:
        raise WmsError("NOT_FOUND", {"article": key})
    article.department = department
    article.department_reviewed = True
    article.save(update_fields=["department", "department_reviewed"])
    audit.record(
        "article", article.pk, "department_set", actor=actor, detail={"department": department}
    )
    return article


#: How far a renumbering chain is followed. A product renumbered twice is
#: ordinary; ten times is a mistake, and following it for ever on the scanning
#: path is how one bad row stops the warehouse.
MAX_RENUMBER_DEPTH = 10


def canonical_article_id(article_id: str) -> str:
    """The number a product is known by now, following BR-89's links.

    One query per hop, and chains are one hop in practice. Callers on the
    scanning path check the direct case first, so this costs nothing at all
    until an article really has been renumbered.
    """
    seen: set[str] = set()
    current = article_id
    for _ in range(MAX_RENUMBER_DEPTH):
        if current in seen:
            break  # a cycle; `link_renumbered` refuses to create one
        seen.add(current)
        following = (
            Article.objects.filter(pk=current)
            .values_list("replaced_by_id", flat=True)
            .first()
        )
        if not following:
            return current
        current = following
    return current


def same_product(one: str, other: str) -> bool:
    """BR-89: two article numbers for one product.

    The order matters not at all — a box under the old number and a line under
    the new one are the same case as the reverse, and the warehouse holds both
    for months after a renumbering.
    """
    if one == other:
        return True
    return canonical_article_id(one) == canonical_article_id(other)


def product_article_ids(article_id: str) -> set[str]:
    """Every article number this one product has been known by. BR-89.

    Both directions: the chain forward to the number in use now, and everything
    that was renumbered *into* that chain. A warehouse holds boxes under the old
    number and the new one at the same time, and an order can name either.
    """
    ids = {article_id}
    current = article_id
    for _ in range(MAX_RENUMBER_DEPTH):
        following = (
            Article.objects.filter(pk=current)
            .values_list("replaced_by_id", flat=True)
            .first()
        )
        if not following or following in ids:
            break
        ids.add(following)
        current = following

    for _ in range(MAX_RENUMBER_DEPTH):
        earlier = set(
            Article.objects.filter(replaced_by_id__in=ids)
            .exclude(pk__in=ids)
            .values_list("pk", flat=True)
        )
        if not earlier:
            break
        ids |= earlier
    return ids


def store_barcodes(codes, *, asked: list[str] = ()) -> int:
    """Keep the barcodes 1C answered with (BR-37, BR-80). Returns how many.

    `codes` are `OneCBarcode`s — anything with `key`, `barcode` and
    `multiplier`. `asked` is every product the question named, answered or not:
    each is stamped `barcodes_fetched_at`, because 1C saying "none" is an answer
    too, and BR-61 then blocks the line and tells a manager.

    **1C is the master record.** A code stored here on another product moves to
    the one 1C names, and nothing here is ever deleted for being absent from an
    answer — 1C keeps both codes of a reprinted bottle (BR-39), and a code
    missing from one reply is more likely a partial reply than a withdrawn
    barcode. A code for a product this WMS has never heard of is skipped: there
    is no name to show a picker, and the product arrives with its first order or
    catalogue sync.
    """
    from apps.common.timeutils import now

    codes = [c for c in codes if c.barcode]
    known = set(
        Article.objects.filter(pk__in={c.key for c in codes}).values_list("pk", flat=True)
    )
    stored = 0
    with transaction.atomic():
        for code in codes:
            if code.key not in known:
                logger.warning(
                    "onec_barcode_unknown_product key=%s barcode=%s", code.key, code.barcode
                )
                continue
            previous = (
                Barcode.objects.filter(pk=code.barcode)
                .values_list("article_id", flat=True)
                .first()
            )
            if previous and previous != code.key:
                logger.warning(
                    "onec_barcode_moved barcode=%s from=%s to=%s", code.barcode, previous, code.key
                )
            Barcode.objects.update_or_create(
                barcode=code.barcode,
                defaults={
                    "article_id": code.key,
                    "multiplier": code.multiplier,
                    "source": BarcodeSource.ONEC,
                    "is_internal": False,
                    "import_ref": None,
                },
            )
            stored += 1
        if asked:
            Article.objects.filter(pk__in=list(asked)).update(barcodes_fetched_at=now())
    return stored


def has_scannable_barcode(article_id: str) -> bool:
    """BR-61, widened by BR-89: can anything on the shelf complete this line?

    A renumbered product carries no barcode under its old number — the codes
    moved with it — so asking about that number alone reports a product nobody
    can pick, and the position is blocked before a picker even claims it. The
    question that matters is whether **this product**, under any of its
    numbers, has a barcode.

    The article's own barcodes are checked first, so nothing here costs anything
    until a product really has been renumbered.
    """
    if Barcode.objects.filter(article_id=article_id).exists():
        return True
    return Barcode.objects.filter(article_id__in=product_article_ids(article_id)).exists()


def link_renumbered(article_id: str, replacement_id: str | None, *, actor) -> Article:
    """BR-89: record that 1C renumbered a product, or undo that.

    The safety of the whole scanning rule rests on this being right: two
    articles linked here are treated as one product, so a box scanning as
    either satisfies a line naming either. Linked wrongly, a picker scans the
    wrong goods and the system agrees with them. Hence a manager only, audited,
    and refused for anything that cannot be a renumbering.
    """
    article = Article.objects.filter(pk=article_id).first()
    if article is None:
        raise WmsError("NOT_FOUND", {"article": article_id})

    if replacement_id is None:
        article.replaced_by = None
        article.save(update_fields=["replaced_by"])
        audit.record("article", article.pk, "renumber_cleared", actor=actor)
        return article

    if replacement_id == article_id:
        raise WmsError("VALIDATION_ERROR", {"fields": {"replacedBy": "same"}})

    replacement = Article.objects.filter(pk=replacement_id).first()
    if replacement is None:
        raise WmsError("NOT_FOUND", {"article": replacement_id})

    # A cycle would make "what is this product called now" unanswerable, and the
    # scanning path would follow it to its depth limit on every scan.
    if canonical_article_id(replacement_id) == article_id:
        raise WmsError("RENUMBER_CYCLE", {"article": article_id, "replacedBy": replacement_id})

    article.replaced_by = replacement
    article.save(update_fields=["replaced_by"])
    audit.record(
        "article", article.pk, "renumbered", actor=actor, detail={"replacedBy": replacement_id}
    )
    logger.info("article_renumbered from=%s to=%s", article_id, replacement_id)
    return article


def match_words(queryset, query: str):
    """Narrow `queryset` to rows matching **every word** in `query`.

    A word matches if it appears anywhere in the name, the brand, or the
    article. So `mobil` finds every MOBIL product and `mobil 10` narrows that to
    the 10W40s — which is how somebody types a search and was not how this
    worked. A single `icontains` looks for the literal string `mobil 10`, and
    the catalogue spells it `MOBIL - 10W40 - …`, so the second word made the
    result set **empty** rather than smaller. Every product name here is
    punctuated like that, so the failure was not an edge case.

    Punctuation-only words are dropped. Somebody pasting a name back in gets
    `MOBIL - 05W40`, and requiring a row to contain `-` is both useless and, on
    a query of nothing but punctuation, a filter that excludes everything.

    Words are ANDed and the order is ignored, so `05w40 mobil` finds the same
    rows as `mobil 05w40`.
    """
    for word in query.split():
        word = word.strip()
        if not any(character.isalnum() for character in word):
            continue
        queryset = queryset.filter(
            Q(name__icontains=word) | Q(article__icontains=word) | Q(brand__icontains=word)
        )
    return queryset


def search_articles(query: str = "", *, filter: str = "all"):
    """Doc 03 §5: `icontains` scans, and a few thousand rows scan in well under a
    millisecond. PostgreSQL full-text search replaces this after the move.

    `barcode_exists` is annotated on every row rather than left to
    `Article.has_barcodes`, which is a property and costs one query per article
    — five hundred of them on the manager's catalogue screen. The annotation is
    deliberately **not** called `has_barcodes`: a property is a data descriptor,
    so an instance attribute of the same name would not shadow it and the
    queries would still run, silently.
    """
    qs = Article.objects.annotate(
        barcode_exists=Exists(Barcode.objects.filter(article=OuterRef("pk")))
    ).prefetch_related("barcodes")
    # Both work queues drop discontinued products, because both are lists of
    # things somebody has to act on and a product 1C no longer sells cannot be
    # ordered, so it can never block a picker. The dashboard counts beside them
    # already excluded these; the lists did not, so a badge reading 3 could sit
    # above a list of five — the same disagreement between a count and the
    # rows under it that this screen has been caught by once already.
    if filter == "unreviewed":  # BR-36 safety net
        qs = qs.filter(department_reviewed=False, is_discontinued=False, replaced_by__isnull=True)
    elif filter == "no-barcode":  # risk R-10: these block a position on arrival
        # BR-89 cuts both ways here, and the queue has to reflect what a picker
        # can actually do:
        #
        # `replaced_by__isnull=True` drops the **old** number — its stock scans
        # under the number that replaced it, so it needs no barcode of its own.
        #
        # The `exclude` drops the **new** number when an older one still carries
        # the barcodes. That is the ordinary shape of a renumbering: 1C sends a
        # new number, the codes stay on the old one for a while, and the product
        # is perfectly pickable through the link. Listing it as blocked would
        # send a manager hunting for a barcode nobody needs to add.
        qs = qs.filter(
            barcode_exists=False, is_discontinued=False, replaced_by__isnull=True
        ).exclude(replaces__barcodes__isnull=False)
    elif filter == "shared-article":
        # BR-90: articles carried by more than one brand. Nothing is wrong with
        # them, and they are the only rows where an order line's brand has to be
        # read (BR-91) — so they are the only rows that can ever stop and ask a
        # manager, and worth showing before that happens rather than after.
        shared = (
            Article.objects.values("article")
            .annotate(n=Count("article"))
            .filter(n__gt=1)
            .values_list("article", flat=True)
        )
        qs = qs.filter(article__in=shared)
    # One matcher, shared with the picker's name search (`returns.services`).
    # Two implementations of "does this product match what somebody typed" is
    # two answers to the same question, and the manager's copy was the one with
    # the multi-word bug.
    if query:
        qs = match_words(qs, query)
    # Ordered by article first, so the two brands sharing one land next to each
    # other on the screen rather than a page apart.
    return qs.order_by("article", "brand")


def barcodes_for(article_id: str):
    """The article's barcodes, smallest pack first — the order a manager reads."""
    return Barcode.objects.filter(article_id=article_id).order_by("multiplier", "barcode")


def export_catalog():
    """BR-46: the department mapping, the WMS's own record, exportable.

    The barcodes beside it are 1C's (BR-37) and are written for reading, not to
    be fed back in — there is no import any more. Same columns as the
    spreadsheet the warehouse used to keep, so an old copy still lines up.
    """
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "barcodes"
    # BR-90: the brand leads, because the pair is what names a product.
    sheet.append(
        ["ბრენდი", "არტიკული", "დასახელება", "განყოფილება", "შტრიხკოდი", "multiplier"]
    )

    # BR-39: codes that share a product and a pack size are written into one
    # cell — two codes for one bottle are one row, as a person reads them.
    rows = (
        Barcode.objects.select_related("article")
        .order_by("article_id", "multiplier", "barcode")
        .iterator()
    )
    for _, group in groupby(rows, key=lambda code: (code.article_id, code.multiplier)):
        codes = list(group)
        article = codes[0].article
        sheet.append(
            [
                article.brand,
                article.article,
                article.name,
                article.get_department_display(),
                BARCODE_CELL_JOIN.join(code.barcode for code in codes),
                codes[0].multiplier,
            ]
        )

    gaps = workbook.create_sheet("no-barcode")
    gaps.append(["ბრენდი", "არტიკული", "დასახელება", "განყოფილება"])
    for article in search_articles(filter="no-barcode"):
        gaps.append(
            [article.brand, article.article, article.name, article.get_department_display()]
        )

    # BR-90: articles two manufacturers share. Not a fault: these are the only
    # products where an order line's brand has to be read at all.
    shared = workbook.create_sheet("shared-article")
    shared.append(["ბრენდი", "არტიკული", "დასახელება", "განყოფილება"])
    for article in search_articles(filter="shared-article"):
        shared.append(
            [article.brand, article.article, article.name, article.get_department_display()]
        )

    return workbook
