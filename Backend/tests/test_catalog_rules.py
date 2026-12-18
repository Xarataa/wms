"""Catalog and barcode-import rules. Doc 02 §10."""

import io

import pytest
from django.db.utils import IntegrityError
from openpyxl import Workbook

from apps.catalog import services
from apps.catalog.models import (
    Article,
    Barcode,
    Department,
)

pytestmark = pytest.mark.django_db

HEADER = ["ბრენდი", "არტიკული", "დასახელება", "განყოფილება", "შტრიხკოდი", "multiplier"]


def with_brand(rows):
    """Fill in the brand for any row written in the old five-column shape.

    BR-90 put a brand column at the front of the sheet. Most of these tests are
    about something else — a multiplier, a duplicate code, an all-or-nothing
    import — and restating product identity in every row would bury what each
    one is actually asserting. So a five-column row borrows the brand the
    catalogue already holds for that article. Write six columns to say
    something about the brand itself.
    """
    brands = dict(Article.objects.values_list("article", "brand"))
    return [row if len(row) == len(HEADER) else [brands.get(row[0], ""), *row] for row in rows]


def spreadsheet(rows) -> io.BytesIO:
    """Build the doc 01 §8 sheet: one row per product **and pack size**.

    Not one row per barcode, which is what this said before BR-39 let a cell
    name several codes. The product still repeats for a second pack size — a
    bottle and a case need a multiplier each — but two codes that mean the same
    pack size share one cell.
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(HEADER)
    for row in with_brand(rows):
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    buffer.name = "barcodes.xlsx"
    return buffer


@pytest.fixture
def articles(db):
    Article.objects.create(
        article="151776", name="MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
        department=Department.OILS, department_reviewed=True,
    )
    Article.objects.create(
        article="FOF-10091", name="AMC - ფილტრი ზეთის - MB CLS",
        department=Department.PARTS, department_reviewed=True,
    )


# --------------------------------------------------------------------------
# Barcodes
# --------------------------------------------------------------------------


def test_br80_one_barcode_never_maps_to_two_articles(articles):
    """The primary key makes it structural, not a rule anyone has to remember."""
    Barcode.objects.create(barcode="4620000000012", article_id="MOBIL~151776", multiplier=1)
    with pytest.raises(IntegrityError):
        Barcode.objects.create(barcode="4620000000012", article_id="AMC~FOF-10091", multiplier=1)


def test_a_product_may_carry_two_barcodes_for_one_pack_size(articles):
    """Once refused, and the warehouse explained why that was wrong.

    A manufacturer reprints a product with a new barcode. The old stock stays
    on the shelf, mixed with the new and perfectly good to sell, for months.
    Both codes are on real boxes and both have to scan, so the catalogue has to
    hold both against the same product and the same pack size.

    What the old constraint protected against was a typo inventing a second
    12-pack, which is harmless: the invented code matches no box and is never
    scanned. The dangerous typo — a code belonging to a *different* real product
    — is still structural, caught by the primary key in the test above.
    """
    Barcode.objects.create(barcode="4620000000029", article_id="MOBIL~151776", multiplier=12)
    Barcode.objects.create(barcode="4620000000036", article_id="MOBIL~151776", multiplier=12)

    assert Barcode.objects.filter(article_id="MOBIL~151776", multiplier=12).count() == 2


# --------------------------------------------------------------------------
# Import — BR-37
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# Departments and lists
# --------------------------------------------------------------------------


def test_br36_confirming_a_department_clears_it_off_the_review_list(db, manager):
    product = Article.objects.create(
        article="NEW-1", name="TOTAL - ახალი", department=Department.PARTS
    )
    assert product.pk == "TOTAL~NEW-1", "BR-90: the key is the brand and the article"
    assert services.search_articles(filter="unreviewed").count() == 1

    services.set_department(product.pk, Department.OILS, actor=manager)

    assert services.search_articles(filter="unreviewed").count() == 0
    assert Article.objects.get(pk=product.pk).department == Department.OILS


def test_r10_the_no_barcode_list_shows_articles_that_would_block_a_position(articles):
    Barcode.objects.create(barcode="4620000000012", article_id="MOBIL~151776", multiplier=1)

    gaps = list(services.search_articles(filter="no-barcode").values_list("pk", flat=True))
    assert gaps == ["AMC~FOF-10091"]


def test_article_search_matches_name_article_or_brand(articles):
    assert services.search_articles("MOBIL").count() == 1
    assert services.search_articles("ფილტრი").count() == 1
    assert services.search_articles("FOF").count() == 1
    # BR-90: the brand is a column now, so it is searchable in its own right
    # and not only by happening to appear in the name.
    assert services.search_articles("amc").count() == 1


def test_br46_the_catalog_exports_in_the_shape_the_import_reads(articles, manager):
    Barcode.objects.create(barcode="4620000000012", article_id="MOBIL~151776", multiplier=1)

    workbook = services.export_catalog()
    rows = list(workbook["barcodes"].iter_rows(values_only=True))

    assert rows[0] == tuple(HEADER)
    assert rows[1][0] == "MOBIL", "BR-90: the brand leads, as the import expects"
    assert rows[1][1] == "151776"
    assert rows[1][4] == "4620000000012"
    # The gap list rides along, so R-10 survives a restore too.
    assert "no-barcode" in workbook.sheetnames


# --------------------------------------------------------------------------
# Applying only what was approved — BR-37
# --------------------------------------------------------------------------


def _plan_for(rows, articles_fixture=None):
    return services.validate_import(spreadsheet(rows))

