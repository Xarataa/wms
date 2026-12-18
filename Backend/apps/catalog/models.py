"""Articles, barcodes, and barcode imports. Doc 03 §5.

The department mapping and the barcode catalog are the WMS's own records, not
copies of anything in 1C (BR-46). 1C supplies article, name, and price and never
barcodes (BR-59).
"""

import hashlib

from django.db import models
from django.db.models import F, Q

INTERNAL_BARCODE_PREFIX = "WMS-"  # BR-69

#: BR-90. Joins the two halves of a product key into one column.
#:
#: A tilde for two reasons. It is unreserved in RFC 3986, so a key drops into a
#: URL path as `/manager/articles/JAPKO~1234` with nothing encoded. And it does
#: not occur in part numbers, which rules out the obvious separators: articles
#: arrive from 1C as opaque strings and really do contain spaces and hyphens
#: (`DEH L5 100 10B13`, `FOF-10091`).
#:
#: "Does not occur" is not "cannot occur", so `ck_article_key_separator` checks
#: rather than trusts. A collision here would silently merge two products, which
#: is the exact failure BR-90 exists to prevent.
KEY_SEPARATOR = "~"

#: BR-91. What separates the brand from the rest of a 1C product name.
#: `JAPKO - ფილტრი ზეთის` — six of six sampled documents keep this convention.
BRAND_SEPARATOR = " - "


def normalise_brand(brand: str) -> str:
    """BR-91: brands are compared, so they are stored one way.

    Trimmed, inner whitespace collapsed, and upper-cased — because 1C has no
    brand field, the value comes out of a name somebody typed, and `Japko` and
    `JAPKO ` are the same manufacturer.

    **Upper-cased only where case exists.** Georgian has no case in ordinary
    writing: `str.upper()` converts mkhedruli to mtavruli, a display style
    nobody writes a product name in. The catalogue screen showed
    `ᲐᲙᲣᲛᲣᲚᲐᲢᲝᲠᲘ` where a manager expected `აკუმულატორი`, and a BR-69 label
    printed for such a product would have carried it onto a shelf. the client's brands
    are Latin in every sample, so this costs nothing today and stops a Georgian
    one being mangled tomorrow.
    """
    collapsed = " ".join(brand.split())
    return collapsed.upper() if collapsed.isascii() else collapsed


def brand_from_name(name: str) -> str:
    """BR-91: the brand is the **first segment** of the product name.

    `JAPKO - ფილტრი ზეთის` -> `JAPKO`.

    **Only the first segment**, which is the whole point. A real order line
    reads `JAPKO - ფილტრი ჰაერის - HYUNDAI SONATA 2014+ KIA OPTIMA 2015+ 2.4`:
    three manufacturers named, and the part belongs to the first. Anything that
    searches the whole string finds all three and settles nothing.

    Returns `""` when the name carries no separator — an unbranded or oddly
    written product. That is not an error here. It only matters when the article
    is shared, and `resolve_product` is where that decision is made.
    """
    head = name.split(BRAND_SEPARATOR, 1)[0] if BRAND_SEPARATOR in name else ""
    return normalise_brand(head)


def product_key(brand: str, article: str) -> str:
    """BR-90: brand and article, in one string, so it can be a single column."""
    return f"{normalise_brand(brand)}{KEY_SEPARATOR}{article}"


def split_product_key(key: str) -> tuple[str, str]:
    """BR-90: a product key back into `(brand, article)`.

    **The key never leaves the WMS.** It is ours — a separator between two
    halves so one column can be the primary key — and 1C has never heard of it.
    Anything crossing that boundary, or landing in a spreadsheet a person
    reads, sends the two halves apart: an event naming `MOBIL~151776` where an
    operator expects `151776` is a part number matching nothing.

    A key with no separator has no brand. Splitting naively would put the
    article number in the brand and send an empty article, which reads
    downstream as a product nobody has any stock of.
    """
    brand, separator, article = key.partition(KEY_SEPARATOR)
    if not separator:
        return "", key
    return brand, article


class BarcodeSource(models.TextChoices):
    """Where a barcode came from.

    1C is the master record now (BR-37, BR-46): the WMS stores a copy of the
    codes it has asked 1C for and never edits them. When 1C answers for a code
    the WMS already holds, 1C's answer replaces what is stored, whatever its
    source.
    """

    # 1C holds the barcodes and the WMS reads them (BR-37). Every code written
    # from now on is this one; the three below are what the WMS wrote while it
    # kept its own catalogue, kept so rows from then still read.
    ONEC = "onec", "1C-დან"
    FILE = "file", "ფაილიდან"
    BY_HAND = "by_hand", "ხელით დამატებული"
    WAREHOUSE = "warehouse", "საწყობის კოდი"  # BR-69, printed and stuck on


class Department(models.TextChoices):
    OILS = "oils", "ზეთები"
    PARTS = "parts", "ნაწილები"
    BOTH = "both", "ორივე"


def internal_barcode_for(key: str, multiplier: int = 1) -> str:
    """BR-69: `WMS-<brand>-<article>-<pack size>`, for a product with no code.

    Takes the **product key** (BR-90), whose separator becomes a hyphen so the
    label reads as one line a person can check against a box. The brand is in
    the code because the article alone does not identify a product: two
    manufacturers sharing an article would otherwise be issued the same label,
    and the second could never be created at all — `barcode` is a primary key.

    Printed as QR, never a fabricated EAN-13, which could collide with a real
    allocated code somewhere in the world.

    **The pack size is part of the code.** A product the warehouse buys loose
    and by the case needs a label for each, and one code per article could not
    say which was which — so a manager could only ever issue one, and the second
    pack size stayed unpickable. It also puts the count on the label itself,
    where somebody holding a case can read it.

    Codes issued before this carried no pack size, and codes issued before the
    brand went into the key carry no brand. Both are left exactly as they are:
    each identifies a real row and may already be printed and stuck on a shelf,
    and rewriting one silently would stop that label working.
    """
    # An empty segment is dropped rather than printed. A product whose 1C name
    # states no manufacturer has no brand (BR-91), and `WMS--NOBAR-1-1` is a
    # label a person has to squint at to check against a box.
    parts = [p for p in key.split(KEY_SEPARATOR) if p]
    return f"{INTERNAL_BARCODE_PREFIX}{'-'.join(parts)}-{multiplier}"


def disambiguated_internal_barcode(key: str, multiplier: int = 1) -> str:
    """BR-69, BR-90: the same label for the rare product whose code is taken.

    **The join above is ambiguous, because both halves may contain a hyphen.**
    Brands do — `MANN-FILTER` — and articles arrive from 1C as opaque strings
    that do too (`FOF-10091`). So `MANN-FILTER` article `10091` and `MANN`
    article `FILTER-10091` produce the identical code, and `barcode` is a
    primary key: the second product could not be issued a label at all, and
    `get_or_create` handed back the first product's row instead. A code printed
    for one product scanning as another is a wrong pick with a green tick, which
    is the exact failure BR-90 exists to prevent.

    The obvious repair is to make every code unambiguous — encode the separator,
    or hash the key into all of them. Both are refused for the same reason:
    **codes already issued are printed and stuck on shelves**, and a format
    change quietly stops those labels matching what the catalogue computes.

    So the common code is left exactly as it was and only the colliding product
    is moved, with a short digest of the product key appended. Deterministic, so
    issuing twice still yields one code; four hex characters, because this has
    to stay readable enough to check against a box by eye.
    """
    digest = hashlib.blake2s(key.encode("utf-8"), digest_size=2).hexdigest().upper()
    return f"{internal_barcode_for(key, multiplier)}-{digest}"


class Article(models.Model):
    """BR-12, BR-36, BR-59, BR-60, BR-90, BR-91.

    The primary key is the **brand and the article together**, which is what
    makes BR-60 structural: there is no name key to join on, so matching an
    order line by product name is impossible rather than merely discouraged.

    **The article alone was the key until 25 August 2026 and was wrong.** Two
    manufacturers routinely stamp the same part number on different parts —
    JAPKO 1234 and FEBI 1234 are two brake pads. Keyed on the article they
    became one row: the name flipped to whichever arrived from 1C last, both
    sets of barcodes hung off it, and a scan of either box satisfied an order
    line naming either. BR-03's guarantee, gone, with a green tick.

    **One derived column rather than a `CompositePrimaryKey`.** Django 5.2 has
    one, and a foreign key cannot point at it. Five models point here — Barcode,
    Position, Scan, FlawedItem, GoodReturn — so a composite key would mean
    carrying the pair through every one of them by hand with nothing in the
    database behind it. A BigAutoField was the other candidate and loses the
    business key from URLs and from the audit log, where a row reading
    `JAPKO~1234` is the difference between a trail and a puzzle.
    """

    key = models.CharField(max_length=192, primary_key=True)  # BR-90: "JAPKO~1234"
    brand = models.CharField(max_length=64)  # BR-91, normalised
    article = models.CharField(max_length=64)  # 1C არტიკული — NOT unique
    name = models.CharField(max_length=512)
    unit = models.CharField(max_length=16, default="ცალი")
    # BR-36: the default is a placeholder, not an assertion. Every unreviewed
    # article shows on the manager's review list until a human confirms it.
    department = models.CharField(
        max_length=16, choices=Department.choices, default=Department.PARTS
    )
    department_reviewed = models.BooleanField(default=False)
    unit_price = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    is_discontinued = models.BooleanField(default=False)
    # BR-89: 1C renumbers a product every few months, and the warehouse keeps
    # boxes under the old number long after. The article is the join key
    # (BR-60), so a renumbered product arrives as a stranger: unreviewed, with
    # no barcodes, while its barcodes stay on the number nobody orders any more.
    #
    # This records that the two numbers are the same product, so a box scanning
    # as either satisfies an order line naming either. Set only by a manager,
    # deliberately, and audited — a link between two products that are *not* the
    # same would let a picker scan the wrong thing and be believed.
    replaced_by = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="replaces",
    )
    first_seen_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # When 1C was last asked for this product's barcodes (BR-37). Null means
    # never: `fetch_missing_barcodes` picks those up. Set even when 1C answered
    # with none, because then BR-61 blocks the line and a manager is told — it
    # is an answer, not a gap in asking.
    barcodes_fetched_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(department__in=["oils", "parts", "both"]),
                name="ck_article_department",
            ),
            # BR-89: an article cannot be its own replacement. Longer cycles are
            # refused by the service, which can walk the chain; this catches the
            # one case the database can see by itself.
            models.CheckConstraint(
                condition=~Q(replaced_by=F("key")),
                name="ck_article_not_replaced_by_itself",
            ),
            # BR-90: the real business key. The primary key is derived from it,
            # so this is belt and braces — but it is the constraint that catches
            # a separator collision, which the primary key by itself cannot tell
            # apart from a genuine repeat.
            models.UniqueConstraint(
                fields=["brand", "article"], name="uniq_article_brand_article"
            ),
            models.CheckConstraint(
                condition=~Q(brand__contains=KEY_SEPARATOR)
                & ~Q(article__contains=KEY_SEPARATOR),
                name="ck_article_key_separator",
            ),
        ]
        indexes = [
            models.Index(fields=["department"], name="ix_article_department"),
            # BR-91's first question on every incoming order line is "how many
            # products carry this article". That runs per line, so it must not
            # scan.
            models.Index(fields=["article"], name="ix_article_number"),
            models.Index(
                fields=["department_reviewed"],
                condition=Q(department_reviewed=False),
                name="ix_article_unreviewed",
            ),
        ]

    def save(self, *args, **kwargs):
        """BR-90, BR-91: a row derives its own key, once, when it is created.

        Anything that makes an `Article` gets the rule for free rather than
        having to remember it, and a row whose key disagrees with its brand and
        article becomes unconstructible rather than merely discouraged — which
        is the same argument that put the pair in the key to begin with.

        **The brand falls back to the first segment of the name** (BR-91), so a
        product built from nothing but what 1C sends still lands under its
        manufacturer.

        **Derived only when `key` is empty, which means only on creation.**
        Brand and article are immutable afterwards: recomputing the key on a
        later save would move the row to a new primary key and orphan its
        barcodes, its department review and every position pointing at it — the
        renumbering disaster of BR-89, caused by an edited character.
        """
        if not self.key:
            self.brand = normalise_brand(self.brand) or brand_from_name(self.name)
            self.key = product_key(self.brand, self.article)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.brand} {self.article} {self.name}"

    @property
    def has_barcodes(self) -> bool:
        return self.barcodes.exists()


class BarcodeImport(models.Model):
    """BR-37: imports validate every row and record who ran them.

    Import is all-or-nothing per file. A half-applied barcode catalog is worse
    than none, because the failure appears at the shelf with a picker standing
    there.
    """

    filename = models.CharField(max_length=255)
    imported_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, related_name="barcode_imports"
    )
    imported_at = models.DateTimeField(auto_now_add=True)
    rows_total = models.IntegerField()
    rows_inserted = models.IntegerField()
    rows_updated = models.IntegerField()
    rows_rejected = models.IntegerField()
    report = models.JSONField()  # per-row rejections with reasons

    class Meta:
        ordering = ["-imported_at"]

    def __str__(self) -> str:
        return f"{self.filename} ({self.rows_total} rows)"


class Barcode(models.Model):
    """BR-37, BR-69, BR-80.

    `barcode` as the primary key makes BR-80 impossible to violate: one barcode
    can never map to two products, because the second insert collides.

    That is also what keeps two brands sharing an article apart without anybody
    hunting for them (BR-90): the two boxes carry different codes, so the
    warehouse walk-through parts them on its own, and a code claimed twice is
    reported alongside the product already holding it.
    """

    barcode = models.CharField(max_length=64, primary_key=True)
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name="barcodes")
    multiplier = models.PositiveIntegerField()  # BR-39: units per presentation
    is_internal = models.BooleanField(default=False)  # BR-69: WMS-<article>
    # Which record this row belongs to, and therefore what happens when the
    # spreadsheet disagrees with it.
    #
    # Stored rather than inferred from `import_ref`, which was the first
    # attempt: that field is `SET_NULL`, so deleting an import record would
    # silently reclassify every barcode it loaded as provisional and let the
    # next file overwrite them. A rule this important cannot hang on a nullable
    # foreign key. `file` is the default because that is what the catalogue is
    # made of; the two stopgaps say so explicitly when they create a row.
    source = models.CharField(
        max_length=16, choices=BarcodeSource.choices, default=BarcodeSource.FILE
    )
    import_ref = models.ForeignKey(
        BarcodeImport, on_delete=models.SET_NULL, null=True, blank=True, related_name="barcodes"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(multiplier__gte=1), name="ck_barcode_multiplier"),
            # **There is deliberately no unique constraint on (article, pack
            # size).** There was one, on the reasoning that a product cannot
            # have two different 12-packs and so a second one is a typo.
            #
            # The warehouse says otherwise. A manufacturer reprints a product
            # with a new barcode, and the old stock stays on the shelf, mixed
            # with the new and perfectly good to sell, for months. Both codes
            # are real, both are on real boxes, and both have to scan. The old
            # rule refused the second one — or, once the spreadsheet became the
            # master record, deleted it — and the remaining old stock became
            # unscannable.
            #
            # What the constraint was protecting against is a typo creating a
            # barcode nobody will ever scan, which is harmless: it matches no
            # box. The dangerous typo — a code that belongs to a *different*
            # real product — is caught by the primary key and reported before
            # any import is applied.
        ]

    def __str__(self) -> str:
        return f"{self.barcode} -> {self.article_id} x{self.multiplier}"

    @property
    def is_provisional(self) -> bool:
        """A stopgap the master spreadsheet outranks (BR-46)."""
        return self.source != BarcodeSource.FILE
