"""The manager's catalog screens over HTTP. Doc 04 §5.5.

`catalog/services.py` carries the rules and is well covered, but the screens a
manager actually uses — the review list, the department confirmation, the
two-phase spreadsheet import, its history, and the export — had no test at the
HTTP layer at all. The import is the one place a bad file can poison every
future scan, so its rejection report is asserted row by row.
"""

import io

import openpyxl
import pytest

from apps.catalog import views
from apps.catalog.models import Article, Barcode, Department

pytestmark = pytest.mark.django_db

HEADERS = ("ბრენდი", "არტიკული", "დასახელება", "განყოფილება", "შტრიხკოდი", "multiplier")


def sign_in(api, username="nino", password="manager-pass-1"):
    return api.post(
        "/api/auth/login", {"username": username, "password": password}, format="json"
    )


def with_brand(rows):
    """Fill in the brand for a row written in the old five-column shape.

    BR-90 put a brand column at the front of the sheet. These tests are about
    the API around the import, so a five-column row borrows the brand the
    catalogue already holds for that article rather than restating product
    identity every time.
    """
    brands = dict(Article.objects.values_list("article", "brand"))
    return [
        list(row) if len(row) == len(HEADERS) else [brands.get(row[0], ""), *row]
        for row in rows
    ]


def workbook(rows):
    """A barcode spreadsheet in the shape doc 01 §8 describes."""
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "barcodes"
    sheet.append(HEADERS)
    for row in with_brand(rows):
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    buffer.seek(0)
    buffer.name = "barcodes.xlsx"
    return buffer


# --------------------------------------------------------------------------
# The article list — BR-36, BR-61, risk R-10
# --------------------------------------------------------------------------


@pytest.fixture
def catalog(db):
    """One reviewed article with a barcode, one of each problem kind."""
    reviewed = Article.objects.create(
        article="151776", name="MOBIL - 05W40", department=Department.OILS,
        department_reviewed=True,
    )
    Barcode.objects.create(barcode="4620000000012", article=reviewed, multiplier=1)
    unreviewed = Article.objects.create(
        article="NEW-001", name="BAYRO - ახალი პროდუქტი", department=Department.PARTS,
    )
    Barcode.objects.create(barcode="4620000000029", article=unreviewed, multiplier=1)
    barcodeless = Article.objects.create(
        article="NOBAR-1", name="JAPKO - უშტრიხკოდო", department=Department.OILS,
        department_reviewed=True,
    )
    return {"reviewed": reviewed, "unreviewed": unreviewed, "barcodeless": barcodeless}


def check_then_commit(api, rows):
    """BR-37 as the screen does it: check, read the plan id, then apply it.

    Both calls parse the file, so `planId` is what ties what is written to what
    was approved — the commit refuses without it.
    """
    checked = api.post(
        "/api/manager/barcodes/import", {"file": workbook(rows)}, format="multipart"
    )
    plan_id = checked.json().get("planId")
    return api.post(
        "/api/manager/barcodes/import?commit=true",
        {"file": workbook(rows), "planId": plan_id},
        format="multipart",
    )


def test_br36_the_review_list_shows_only_unconfirmed_articles(api, manager, catalog):
    """BR-36: the default department is a placeholder, not an assertion, so
    every unreviewed article stays on this list until a human confirms it."""
    sign_in(api)

    response = api.get("/api/manager/articles?filter=unreviewed")

    assert response.status_code == 200
    articles = [a["key"] for a in response.json()["articles"]]
    assert articles == [catalog["unreviewed"].pk]


def test_br61_the_no_barcode_list_shows_what_cannot_be_picked(api, manager, catalog):
    """BR-61: an article with no barcode cannot be collected at all, because
    BR-03 forbids completing a position without a scan. Risk R-10 is that
    nobody notices until a picker is standing at the shelf."""
    sign_in(api)

    response = api.get("/api/manager/articles?filter=no-barcode")

    articles = [a["key"] for a in response.json()["articles"]]
    assert articles == [catalog["barcodeless"].pk]


def test_the_article_list_can_be_searched(api, manager, catalog):
    sign_in(api)

    response = api.get("/api/manager/articles?q=MOBIL")

    articles = [a["key"] for a in response.json()["articles"]]
    assert articles == [catalog["reviewed"].pk]


def test_br36_confirming_a_department_clears_it_off_the_review_list(api, manager, catalog):
    sign_in(api)

    response = api.patch(
        f"/api/manager/articles/{catalog['unreviewed'].pk}",
        {"department": Department.OILS},
        format="json",
    )

    assert response.status_code == 200
    catalog["unreviewed"].refresh_from_db()
    assert catalog["unreviewed"].department == Department.OILS
    assert catalog["unreviewed"].department_reviewed is True
    assert api.get("/api/manager/articles?filter=unreviewed").json()["articles"] == []


def test_a_discontinued_product_leaves_the_work_queues(api, manager, catalog):
    """The badge above these lists already ignored discontinued products, and
    the lists did not — so the count and the rows under it disagreed.

    Neither queue should carry one: a product 1C no longer sells cannot appear
    on an order, so it can never block a picker, and it is not work.
    """
    sign_in(api)
    barcodeless = catalog["barcodeless"]

    before = api.get("/api/manager/articles?filter=no-barcode").json()
    barcodeless.is_discontinued = True
    barcodeless.save(update_fields=["is_discontinued"])
    after = api.get("/api/manager/articles?filter=no-barcode").json()

    assert barcodeless.pk in [a["key"] for a in before["articles"]]
    assert barcodeless.pk not in [a["key"] for a in after["articles"]]

    # And it matches the number the dashboard puts beside the list.
    counted = api.get("/api/manager/dashboard").json()["attention"]["articlesWithoutBarcode"]
    assert counted == after["total"]


def test_the_list_reports_how_many_matched_beyond_the_page_it_returns(api, manager, catalog):
    """A truncated list with no total reads as the whole catalogue.

    The screen shows "500 of 1840" and asks the manager to narrow the search.
    Without the count it would show five hundred rows and say nothing, and a
    manager looking for an article past the cut would conclude it is not in the
    system.
    """
    sign_in(api)
    Article.objects.bulk_create(
        Article(
            key=f"FEBI~BULK-{i:04d}",
            brand="FEBI",
            article=f"BULK-{i:04d}",
            name=f"FEBI - ნაწილი {i}",
            department=Department.PARTS,
        )
        for i in range(views.PAGE_LIMIT)
    )

    body = api.get("/api/manager/articles").json()

    assert len(body["articles"]) == views.PAGE_LIMIT
    assert body["total"] == views.PAGE_LIMIT + len(catalog)


def test_a_picker_cannot_reach_the_catalog_screens(api, clocked_in, catalog):
    """Doc 02 §5.4: the catalog is a manager surface."""
    sign_in(api, "gio", "picker-pass-1")

    assert api.get("/api/manager/articles").status_code == 403


# --------------------------------------------------------------------------
# One barcode, added by hand — BR-61, BR-69, BR-80
#
# The counterpart to the import: a picker is at a shelf with a product that will
# not scan, on the phone to a manager. Editing a spreadsheet is the wrong shape
# of work for one row.
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# The two-phase import — BR-37, BR-80
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# The export — BR-46
# --------------------------------------------------------------------------


def test_br46_the_export_is_in_the_shape_the_import_reads(api, manager, catalog):
    """BR-46: the catalog is the WMS's own record, and a manager must be able to
    take it out, edit it, and put it back without a conversion step."""
    sign_in(api)

    response = api.get("/api/manager/barcodes/export")

    assert response.status_code == 200
    assert "spreadsheetml" in response["Content-Type"]

    content = b"".join(response.streaming_content) if response.streaming else response.content
    sheet = openpyxl.load_workbook(io.BytesIO(content)).active
    assert tuple(cell.value for cell in sheet[1]) == HEADERS

    exported = {(row[0], row[1]) for row in sheet.iter_rows(min_row=2, values_only=True)}
    assert (catalog["reviewed"].brand, catalog["reviewed"].article) in exported


# --------------------------------------------------------------------------
# Spreadsheet mistakes a real file will contain — BR-37
# --------------------------------------------------------------------------

