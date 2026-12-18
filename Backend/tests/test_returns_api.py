"""The returns and flawed-goods endpoints over HTTP. Doc 04 §3, §5.4.

`returns/services.py` is fully covered, but the view layer is where the guards,
the multipart upload, the photo stream, and the `410 PHOTO_PURGED` answer live —
and none of it had a test. Doc 02 §10 asks for exactly this level: "Auth,
permission classes, `IsClockedIn`, every error code".
"""

import io
from datetime import timedelta

import pytest
from PIL import Image

from apps.common.timeutils import now
from apps.returns.models import FlawedItem, FlawedSource, FlawedStatus, GoodReturn

pytestmark = pytest.mark.django_db


def sign_in(api, username: str, password: str):
    return api.post(
        "/api/auth/login", {"username": username, "password": password}, format="json"
    )


def photo_bytes(size=(2000, 1200)):
    """A real JPEG large enough that the doc 02 §5.8 resize actually runs."""
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, format="JPEG")
    buffer.seek(0)
    buffer.name = "IMG_4471.jpg"
    return buffer


# --------------------------------------------------------------------------
# Identify and good returns — doc 04 §3
# --------------------------------------------------------------------------


def test_br25_identifying_a_return_needs_no_order_reference(api, clocked_in, oil_article):
    """BR-25: a customer brings something back with no paperwork at all."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post("/api/returns/identify", {"barcode": "4620000000012"}, format="json")

    assert response.status_code == 200
    body = response.json()
    # BR-90: `key` identifies the product and is what the write endpoints take;
    # `brand` and `article` are the halves a picker reads. This used to send the
    # key as `article`, and the screen printed `MOBIL~151776`.
    assert body["key"] == oil_article.pk
    assert body["brand"] == "MOBIL"
    assert body["article"] == "151776"
    assert body["itemName"] == oil_article.name
    assert body["multiplier"] == 1
    # Nothing about an order was asked for, and nothing was needed.
    assert "orderId" not in body


def test_br94_a_picker_can_find_a_product_by_name_over_the_wire(
    api, clocked_in, oil_article
):
    """BR-94, for goods that carry no barcode at all. A `GET`, because it is a
    read and it is typed into — the app can cache and de-duplicate it as
    somebody types, which a POST would defeat."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.get("/api/returns/search?q=mobil+05w40")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["key"] == oil_article.pk
    assert body["items"][0]["brand"] == "MOBIL"
    assert body["items"][0]["article"] == "151776"


def test_identifying_an_unknown_barcode_is_rejected(api, clocked_in, oil_article):
    sign_in(api, "gio", "picker-pass-1")

    response = api.post("/api/returns/identify", {"barcode": "0000000000000"}, format="json")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNKNOWN_BARCODE"


def test_a_good_return_is_recorded_over_the_wire(api, clocked_in, oil_article):
    """BR-26: sellable stock goes back, and 1C is told."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        "/api/returns/good",
        {"article": oil_article.pk, "qty": 2, "customerName": "შპს ავტოპარტი"},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["qty"] == 2
    assert GoodReturn.objects.count() == 1


def test_a_good_return_retry_over_the_wire_records_once(api, clocked_in, oil_article):
    from tests.conftest import new_uuid

    sign_in(api, "gio", "picker-pass-1")
    key = str(new_uuid())
    body = {"article": oil_article.pk, "qty": 2, "clientUuid": key}

    first = api.post("/api/returns/good", body, format="json")
    second = api.post("/api/returns/good", body, format="json")

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert GoodReturn.objects.count() == 1


def test_a_long_product_key_is_accepted_on_a_good_return(api, clocked_in):
    from apps.catalog.models import Article, Department

    article = Article.objects.create(
        brand="B" * 64,
        article="A" * 64,
        name="long key",
        department=Department.OILS,
        department_reviewed=True,
    )
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        "/api/returns/good",
        {"article": article.pk, "qty": 1},
        format="json",
    )

    assert response.status_code == 201
    assert GoodReturn.objects.get().article_id == article.pk


def test_returns_require_a_clocked_in_picker(api, oils_picker, oil_article):
    """BR-70 gates the returns desk like every other picker action."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post("/api/returns/identify", {"barcode": "4620000000012"}, format="json")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "NOT_CLOCKED_IN"


# --------------------------------------------------------------------------
# Flawed goods — BR-29, BR-30
# --------------------------------------------------------------------------


def test_br29_a_flawed_report_without_a_photo_is_refused(api, clocked_in, oil_article):
    """BR-29: the photo is the evidence, so it is not optional."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        "/api/returns/flawed",
        {"article": oil_article.pk, "qty": 1, "reason": "ბოთლი გატეხილია"},
        format="multipart",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "PHOTO_REQUIRED"
    assert FlawedItem.objects.count() == 0


def test_br29_a_flawed_report_with_a_photo_is_recorded(api, clocked_in, oil_article):
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        "/api/returns/flawed",
        {
            "article": oil_article.pk,
            "qty": 1,
            "reason": "ბოთლი გატეხილია",
            "photo": photo_bytes(),
        },
        format="multipart",
    )

    assert response.status_code == 201
    body = response.json()
    # BR-30: a customer return, so a later write-off must not touch 1C stock.
    assert body["source"] == FlawedSource.CUSTOMER_RETURN
    assert body["reason"] == "ბოთლი გატეხილია"
    assert body["photoAvailable"] is True


def test_br30_a_shelf_found_item_is_recorded_with_the_other_source(
    api, clocked_in, oil_article
):
    """BR-30: this unit was counted as sellable, so its write-off reaches 1C."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        "/api/flawed/shelf-found",
        {"article": oil_article.pk, "qty": 2, "reason": "დაჟანგული", "photo": photo_bytes()},
        format="multipart",
    )

    assert response.status_code == 201
    assert response.json()["source"] == FlawedSource.SHELF_FOUND


# --------------------------------------------------------------------------
# The manager's register — doc 04 §5.4
# --------------------------------------------------------------------------


@pytest.fixture
def reported(api, clocked_in, oil_article):
    """One flawed item, reported by a picker through the real endpoint."""
    sign_in(api, "gio", "picker-pass-1")
    api.post(
        "/api/returns/flawed",
        {
            "article": oil_article.pk,
            "qty": 1,
            "reason": "ბოთლი გატეხილია",
            "photo": photo_bytes(),
        },
        format="multipart",
    )
    api.post("/api/auth/logout")
    return FlawedItem.objects.get()


def test_the_flawed_register_lists_what_pickers_reported(api, manager, reported):
    sign_in(api, "nino", "manager-pass-1")

    response = api.get("/api/manager/flawed")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [i["id"] for i in items] == [reported.pk]
    assert items[0]["reportedBy"] == "Giorgi K."


def test_br56_a_write_off_carries_the_comment_over_the_wire(api, manager, reported):
    """BR-56: a write-off is a decision, and the decision is recorded."""
    sign_in(api, "nino", "manager-pass-1")

    response = api.post(
        f"/api/manager/flawed/{reported.pk}/write-off",
        {"comment": "ჩამოწერილია"},
        format="json",
    )

    assert response.status_code == 200
    assert response.json()["status"] == FlawedStatus.WRITTEN_OFF
    reported.refresh_from_db()
    assert reported.manager_comment == "ჩამოწერილია"


def test_a_picker_cannot_write_off(api, clocked_in, reported):
    """Doc 02 §5.4: write-off is a manager decision."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        f"/api/manager/flawed/{reported.pk}/write-off", {"comment": "x"}, format="json"
    )

    assert response.status_code == 403


def test_the_register_can_be_filtered_by_status(api, manager, reported):
    """BR-56: the register is the manager's working queue, so it separates what
    still needs a decision from what has already been written off."""
    sign_in(api, "nino", "manager-pass-1")

    recorded = api.get("/api/manager/flawed?status=recorded").json()["items"]
    assert [i["id"] for i in recorded] == [reported.pk]

    assert api.get("/api/manager/flawed?status=written_off").json()["items"] == []

    api.post(
        f"/api/manager/flawed/{reported.pk}/write-off", {"comment": "ჩამოწერილია"},
        format="json",
    )

    assert api.get("/api/manager/flawed?status=recorded").json()["items"] == []
    written = api.get("/api/manager/flawed?status=written_off").json()["items"]
    assert [i["id"] for i in written] == [reported.pk]


# --------------------------------------------------------------------------
# The photo — streamed, guarded, and eventually gone
# --------------------------------------------------------------------------


def test_the_photo_is_streamed_to_a_manager(api, manager, reported):
    """`MEDIA_URL` is None: photos never leave disk except through this view."""
    sign_in(api, "nino", "manager-pass-1")

    response = api.get(f"/api/manager/flawed/{reported.pk}/photo")

    assert response.status_code == 200
    assert response["Content-Type"] == "image/jpeg"
    assert b"".join(response.streaming_content)[:2] == b"\xff\xd8"  # a real JPEG


def test_a_picker_cannot_fetch_a_flawed_photo(api, clocked_in, reported):
    sign_in(api, "gio", "picker-pass-1")

    response = api.get(f"/api/manager/flawed/{reported.pk}/photo")

    assert response.status_code == 403


def test_the_photo_of_an_unknown_item_is_not_found(api, manager):
    sign_in(api, "nino", "manager-pass-1")

    response = api.get("/api/manager/flawed/999999/photo")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_br79_the_photo_answers_410_once_purged_and_the_record_remains(
    api, manager, reported, settings
):
    """BR-79: photos last 2 weeks, the record lasts forever.

    The manager must be told which of the two happened — a bare 404 would read
    as "no such item" and cast doubt on a record that is still perfectly valid.
    """
    from django.core.management import call_command

    FlawedItem.objects.filter(pk=reported.pk).update(
        reported_at=now() - timedelta(days=settings.PHOTO_RETENTION_DAYS + 1)
    )
    call_command("purge_photos")

    sign_in(api, "nino", "manager-pass-1")
    response = api.get(f"/api/manager/flawed/{reported.pk}/photo")

    assert response.status_code == 410
    error = response.json()["error"]
    assert error["code"] == "PHOTO_PURGED"
    assert error["details"]["days"] == settings.PHOTO_RETENTION_DAYS
    assert error["messageKa"]

    # The record itself survives, and says the photo is gone rather than lying.
    listing = api.get("/api/manager/flawed").json()["items"]
    assert listing[0]["id"] == reported.pk
    assert listing[0]["photoAvailable"] is False
    assert listing[0]["reason"] == "ბოთლი გატეხილია"


# --------------------------------------------------------------------------
# Malformed uploads — doc 04 §3, BR-29
# --------------------------------------------------------------------------


def _flawed(api, oil_article, **fields):
    body = {"article": oil_article.pk, "qty": 1, "reason": "გატეხილია", **fields}
    return api.post("/api/returns/flawed", body, format="multipart")


def test_a_file_that_is_not_an_image_is_refused_rather_than_crashing(
    api, clocked_in, oil_article
):
    """A text file renamed `.jpg` reached `Image.open` and raised.

    The serializer that would have caught it was wired into `@extend_schema`
    for the generated documentation and never instantiated, so nothing checked
    the upload at all. The resulting 500 is worse than it looks on this path:
    the picker's app reads a non-JSON error as a `NetworkError`, which
    `isRetryable` reports as worth retrying — so it retries forever, in front of
    somebody standing at a shelf holding damaged goods.
    """
    sign_in(api, "gio", "picker-pass-1")
    not_an_image = io.BytesIO(b"this is not a JPEG, whatever the name says")
    not_an_image.name = "IMG_4471.jpg"

    response = _flawed(api, oil_article, photo=not_an_image)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert FlawedItem.objects.count() == 0


# An absent or empty `qty` is not in this list: the field is optional with a
# default of 1, so "I did not say" and "one" mean the same thing here.
@pytest.mark.parametrize("qty", ["abc", "1.5", "-3", "0"])
def test_a_quantity_that_is_not_a_positive_whole_number_is_refused(
    api, clocked_in, oil_article, qty
):
    """`int(request.data.get("qty") or 1)` raised `ValueError` on the first
    three of these and accepted the last two."""
    sign_in(api, "gio", "picker-pass-1")

    response = _flawed(api, oil_article, qty=qty, photo=photo_bytes())

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert FlawedItem.objects.count() == 0


def test_br29_a_missing_photo_still_says_so_by_name(api, clocked_in, oil_article):
    """The serializer must not pre-empt BR-29's designed state with a generic
    validation error — `PHOTO_REQUIRED` is what tells the picker what to do."""
    sign_in(api, "gio", "picker-pass-1")

    response = api.post(
        "/api/returns/flawed",
        {"article": oil_article.pk, "qty": 1, "reason": "გატეხილია"},
        format="multipart",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "PHOTO_REQUIRED"


def test_br29_a_missing_reason_still_says_so_by_name(api, clocked_in, oil_article):
    sign_in(api, "gio", "picker-pass-1")

    response = _flawed(api, oil_article, reason="", photo=photo_bytes())

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "REASON_REQUIRED"


def test_a_real_photo_still_goes_through_after_all_that(api, clocked_in, oil_article):
    """The guard rails must not have closed the road."""
    sign_in(api, "gio", "picker-pass-1")

    response = _flawed(api, oil_article, photo=photo_bytes())

    assert response.status_code == 201
    assert FlawedItem.objects.get().qty == 1


def test_the_flawed_register_is_paged_and_says_how_much_it_is_not_showing(
    api, manager, reported, oil_article, oils_picker
):
    """BR-56 keeps a written-off item in the register for ever, so this response
    had no ceiling — and it is polled every ten seconds.

    The same defect `PAGE_LIMIT` was introduced for on the issue queue and the
    manager's order list. The ETag does not save it: `conditional()` hashes the
    payload it is handed, so every row is fetched and serialised before anything
    can answer 304.
    """
    from apps.returns.models import FlawedItem
    from apps.returns.views import PAGE_LIMIT

    FlawedItem.objects.bulk_create(
        [
            FlawedItem(
                article=oil_article,
                item_name=oil_article.name,
                source=reported.source,
                qty=1,
                reason="დაზიანებული",
                reported_by=oils_picker,
            )
            for _ in range(PAGE_LIMIT + 5)
        ]
    )
    sign_in(api, "nino", "manager-pass-1")

    body = api.get("/api/manager/flawed").json()

    assert len(body["items"]) == PAGE_LIMIT
    # The unpaged count, so the cap never reads as the whole register.
    assert body["total"] == PAGE_LIMIT + 6
