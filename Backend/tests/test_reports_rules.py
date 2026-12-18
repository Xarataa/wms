"""Report rules. BR-33, BR-42, BR-43. Doc 02 §10."""

from datetime import timedelta
from decimal import Decimal

import pytest

from apps.catalog.models import Department
from apps.common.money import vat_of
from apps.common.timeutils import business_date, now
from apps.orders.models import Channel, Order, OrderStatus, Position, PositionStatus
from apps.reports import services
from tests.conftest import new_uuid

pytestmark = pytest.mark.django_db


@pytest.fixture
def completed_order(db, oil_article, oils_picker):
    """One order for 2 units at 150.00 less a 60.00 discount — the doc 01 example."""
    from apps.accounts.services import clock_in
    from apps.picking.services import claim_position, record_scan

    order = Order.objects.create(
        doc_year=2026,
        doc_number="10002",
        customer_name="ირაკლი შანიძე",
        customer_code="01000000001",
        channel="distributor",
        driver_name="ლაშა ტესტაძე",
        order_date=business_date(),
        business_date=business_date(),
        received_at=now(),
    )
    position = Position.objects.create(
        order=order,
        article=oil_article,
        line_name=oil_article.name,
        department=Department.OILS,
        qty_required=2,
        unit_price_gross=Decimal("150.0000"),
        discount=Decimal("60.00"),
        amount_net=Decimal("240.00"),
    )
    clock_in(oils_picker)
    claim_position(oils_picker, position.pk)
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    record_scan(oils_picker, position.pk, "4620000000012", new_uuid())
    order.refresh_from_db()
    return order


def today_range():
    day = business_date()
    return day, day


def test_br43_revenue_is_post_discount_and_vat_inclusive(completed_order):
    """`240.00` net, not the `300.00` gross that preceded the discount."""
    report = services.build_report(*today_range())

    assert report["completedOrders"] == 1
    assert report["itemsSold"] == 2
    row = report["revenueByChannel"][0]
    assert row["channel"] == "distributor"
    assert row["net"] == "240.00"


def test_br43_vat_is_shown_separately_and_is_contained_in_the_total(completed_order):
    """the client's documents print `სულ: 350.00` with `მათ შორის დღგ: 53.39`."""
    report = services.build_report(*today_range())
    row = report["revenueByChannel"][0]

    # 240.00 at 18% inclusive → 36.61 contained VAT.
    assert row["vat"] == "36.61"
    assert vat_of(Decimal("350.00")) == Decimal("53.39")


def test_br43_distributor_revenue_breaks_out_by_driver(completed_order):
    report = services.build_report(*today_range())
    assert report["revenueByChannel"][0]["driverName"] == "ლაშა ტესტაძე"


def test_br43_the_total_is_summed_on_the_server(completed_order):
    """The screen must not add these up itself.

    Doc 05 §3.10 requires the figures to reconcile line-for-line against a 1C
    printout. A total added up in a browser eventually disagrees with the
    exported spreadsheet over identical data, and what a manager notices is the
    disagreement, not its cause — after which they stop trusting both numbers.
    """
    report = services.build_report(*today_range())

    assert report["totals"] == {"net": "240.00", "vat": "36.61"}


def test_the_total_is_the_sum_of_the_rows_it_is_shown_beside(db, oil_article, parts_article):
    """A bottom line that does not match the column above it is worse than no
    bottom line at all."""
    from decimal import Decimal

    from apps.common.timeutils import now
    from apps.orders.models import Channel, Order, OrderStatus, Position, PositionStatus

    for index, (channel, amount) in enumerate(
        ((Channel.DISTRIBUTOR, "1000.00"), (Channel.SHOP, "250.50"))
    ):
        order = Order.objects.create(
            doc_year=2026,
            doc_number=f"9000{index}",
            customer_name="ტესტი",
            channel=channel,
            driver_name="ლაშა" if channel == Channel.DISTRIBUTOR else None,
            order_date=now().date(),
            business_date=now().date(),
            received_at=now(),
            status=OrderStatus.COMPLETED,
            completed_at=now(),
        )
        Position.objects.create(
            order=order,
            article=oil_article,
            line_name=oil_article.name,
            department="oils",
            qty_required=1,
            qty_picked=1,
            status=PositionStatus.COMPLETED,
            amount_net=Decimal(amount),
        )

    report = services.build_report(*today_range())

    rows = report["revenueByChannel"]
    assert sum(Decimal(row["net"]) for row in rows) == Decimal(report["totals"]["net"])
    assert sum(Decimal(row["vat"]) for row in rows) == Decimal(report["totals"]["vat"])


def test_an_empty_range_still_carries_a_total(completed_order):
    """Zero, not a missing key: a screen reading `totals.net` on an empty month
    would show nothing where it should show zero."""
    from datetime import date

    report = services.build_report(date(2020, 1, 1), date(2020, 1, 2))

    assert report["totals"] == {"net": "0.00", "vat": "0.00"}


def test_br09_a_shop_row_names_the_channel_and_carries_no_driver(db, oil_article):
    """Shop is one row with no driver; distributor breaks out per truck.

    BR-09: shop orders never group and have no driver, because there is no
    truck to reconcile. The row still has to name its channel — a blank in the
    first column would read as a continuation of the row above it, which is a
    distributor's.
    """
    order = Order.objects.create(
        doc_year=2026,
        doc_number="77100",
        customer_name="შპს მაღაზია",
        channel=Channel.SHOP,
        driver_name=None,
        order_date=now().date(),
        business_date=now().date(),
        received_at=now(),
        status=OrderStatus.COMPLETED,
        completed_at=now(),
    )
    Position.objects.create(
        order=order,
        article=oil_article,
        line_name=oil_article.name,
        department=Department.OILS,
        qty_required=1,
        qty_picked=1,
        status=PositionStatus.COMPLETED,
        amount_net=Decimal("480.00"),
    )

    row = services.build_report(*today_range())["revenueByChannel"][0]

    assert row["channel"] == "shop"
    assert row["net"] == "480.00"
    # Absent rather than empty: the screen renders a dash, and a spreadsheet
    # cell stays blank instead of holding a stray character in a data column.
    assert "driverName" not in row


def _first_revenue_row(sheet) -> int:
    """Where the revenue table starts, found rather than counted.

    Three tests used to name row 11 outright, and adding one line to the summary
    above moved all three at once. The header is the landmark that does not
    move for reasons unrelated to what these tests are about.
    """
    for row in range(1, 60):
        if sheet.cell(row=row, column=1).value == "არხი":
            return row + 1
    raise AssertionError("the revenue table's header is missing")


def test_the_spreadsheet_leaves_a_shop_row_driver_blank(db, oil_article):
    """A dash belongs on screen, not in a column somebody might sort or filter."""
    order = Order.objects.create(
        doc_year=2026,
        doc_number="77101",
        customer_name="შპს მაღაზია",
        channel=Channel.SHOP,
        order_date=now().date(),
        business_date=now().date(),
        received_at=now(),
        status=OrderStatus.COMPLETED,
        completed_at=now(),
    )
    Position.objects.create(
        order=order,
        article=oil_article,
        line_name=oil_article.name,
        department=Department.OILS,
        qty_required=1,
        qty_picked=1,
        status=PositionStatus.COMPLETED,
        amount_net=Decimal("480.00"),
    )

    sheet = services.export_xlsx(services.build_report(*today_range()))["ანგარიში"]

    first = _first_revenue_row(sheet)
    assert sheet.cell(row=first, column=1).value == "მაღაზია"
    assert sheet.cell(row=first, column=2).value == ""


def test_br42_a_later_price_change_never_alters_an_issued_report(
    completed_order, oil_article
):
    """The report reads the position snapshot, not the live catalog price."""
    before = services.build_report(*today_range())

    oil_article.unit_price = Decimal("999.0000")
    oil_article.save(update_fields=["unit_price"])

    after = services.build_report(*today_range())
    assert after["revenueByChannel"] == before["revenueByChannel"]


def test_the_movement_audit_reports_sent_returned_and_flawed(
    completed_order, oil_article, oils_picker
):
    from apps.returns.services import record_good_return

    record_good_return(oils_picker, article_id=oil_article.pk, qty=1)

    report = services.build_report(*today_range())
    movement = next(m for m in report["movements"] if m["key"] == oil_article.pk)

    assert movement["brand"] == "MOBIL"
    assert movement["article"] == "151776"
    assert movement["qtySent"] == 2
    assert movement["qtyReturnedGood"] == 1
    assert movement["qtyFlawed"] == 0


def _report_flawed(picker, article, *, source, qty=1):
    """One damage report, through the service so BR-29's photo and reason exist."""
    import io

    from PIL import Image

    from django.core.files.uploadedfile import SimpleUploadedFile

    from apps.returns import services as returns_services

    buffer = io.BytesIO()
    Image.new("RGB", (40, 40), (120, 120, 120)).save(buffer, format="JPEG")
    return returns_services.record_flawed(
        picker,
        article_id=article.pk,
        qty=qty,
        reason="დაზიანებულია",
        photo=SimpleUploadedFile("d.jpg", buffer.getvalue(), content_type="image/jpeg"),
        source=source,
    )


def test_a_cleared_report_is_not_counted_as_damage(
    completed_order, oil_article, oils_picker, manager
):
    """`not_flawed` is a correction, not a disposal. The unit is on a shelf, and
    a column calling it damaged contradicts both the register and — since BR-93
    — what 1C has been told about it."""
    from apps.returns import services as returns_services
    from apps.returns.models import FlawedSource

    item = _report_flawed(oils_picker, oil_article, source=FlawedSource.SHELF_FOUND, qty=4)

    before = services.build_report(*today_range())
    assert next(
        m for m in before["movements"] if m["key"] == oil_article.pk
    )["qtyFlawed"] == 4

    returns_services.dismiss_flawed(item.pk, "ვარგისია", actor=manager)

    after = next(
        m for m in services.build_report(*today_range())["movements"]
        if m["key"] == oil_article.pk
    )
    assert after["qtyFlawed"] == 0
    # Nothing came back from anywhere and it went to the shelf it was taken
    # from, so it belongs in neither column.
    assert after["qtyReturnedGood"] == 0


def test_a_cleared_customer_return_is_counted_as_returned_good(
    completed_order, oil_article, oils_picker, manager
):
    """BR-93 credits 1C's stock for it, so the audit has to agree. It has no
    `GoodReturn` row — the picker called it damaged, so none was written."""
    from apps.returns import services as returns_services
    from apps.returns.models import FlawedSource

    item = _report_flawed(
        oils_picker, oil_article, source=FlawedSource.CUSTOMER_RETURN, qty=3
    )
    returns_services.dismiss_flawed(item.pk, "ვარგისია", actor=manager)

    movement = next(
        m for m in services.build_report(*today_range())["movements"]
        if m["key"] == oil_article.pk
    )
    assert movement["qtyFlawed"] == 0
    assert movement["qtyReturnedGood"] == 3


def test_a_written_off_report_is_still_counted_as_damage(
    completed_order, oil_article, oils_picker, manager
):
    """Only the correction is excluded. A write-off is damage that stands, and an
    undecided report is damage nobody has ruled on yet — both belong here, or
    the column would empty itself every time a manager acted."""
    from apps.returns import services as returns_services
    from apps.returns.models import FlawedSource

    item = _report_flawed(oils_picker, oil_article, source=FlawedSource.SHELF_FOUND, qty=2)
    returns_services.write_off(item.pk, "ჩამოიწერა", actor=manager)

    movement = next(
        m for m in services.build_report(*today_range())["movements"]
        if m["key"] == oil_article.pk
    )
    assert movement["qtyFlawed"] == 2


def test_a_range_outside_the_order_reports_nothing(completed_order):
    day = business_date() - timedelta(days=10)
    report = services.build_report(day, day)

    assert report["completedOrders"] == 0
    assert report["itemsSold"] == 0
    assert report["revenueByChannel"] == []


def test_an_incomplete_order_is_not_counted(db, oil_article, order):
    """The report reconciles against the 1C printout, which counts realizations."""
    report = services.build_report(*today_range())
    assert report["completedOrders"] == 0


def test_br88_the_report_says_how_much_went_out_unscanned(db, manager, completed_order):
    """BR-88, and the question the report could not answer.

    A manually completed position counts as sold, which is right — the units did
    leave. But "how much of last month went out **without being scanned**" is a
    question somebody was always going to ask, and it is the number that says
    whether the scanner, the labels or the catalogue is failing.
    """
    from apps.picking import services as picking

    report = services.build_report(*today_range())
    assert report["manuallyCompleted"] == {"positions": 0, "units": 0}

    # Reach for the override on a position of the very same order.
    position = completed_order.positions.first()
    position.manually_completed_by = manager
    position.manual_reason = "შტრიხკოდი არ იკითხება"
    position.save(update_fields=["manually_completed_by", "manual_reason"])
    assert picking is not None  # the override's own rules are tested in picking

    report = services.build_report(*today_range())
    assert report["manuallyCompleted"]["positions"] == 1
    assert report["manuallyCompleted"]["units"] == position.qty_picked
    # Still counted as sold: the units did leave the warehouse.
    assert report["itemsSold"] == position.qty_picked


def test_the_xlsx_export_carries_the_same_numbers(completed_order):
    report = services.build_report(*today_range())
    workbook = services.export_xlsx(report)

    summary = workbook["ანგარიში"]
    assert summary["B4"].value == 1  # completed orders
    assert summary["B5"].value == 2  # items sold
    assert summary["B6"].value == 0  # BR-88: units that went out unscanned
    assert summary["B8"].value == Decimal("240.00")  # the same total as the screen

    movements = list(workbook["მოძრაობა"].iter_rows(values_only=True))
    assert movements[1][:3] == ("ბრენდი", "არტიკული", "დასახელება")
    assert movements[2][0] == "MOBIL"
    assert movements[2][1] == "151776"
    assert movements[2][3] == 2


def test_money_in_the_spreadsheet_is_a_number_excel_can_total(completed_order):
    """A manager selects the column and expects a sum.

    Written as text it totals to zero, which reads as the report being wrong
    rather than the file being badly built — and there is no way to tell the
    two apart from the outside.
    """
    workbook = services.export_xlsx(services.build_report(*today_range()))
    summary = workbook["ანგარიში"]

    amount = summary.cell(row=_first_revenue_row(summary), column=3)

    assert isinstance(amount.value, Decimal)
    assert amount.number_format == services.MONEY_FORMAT


def test_the_spreadsheet_names_the_channel_in_georgian(completed_order):
    """`distributor` in a column a Georgian manager reads is the same defect as
    a raw identifier on screen (doc 06 §4.5)."""
    workbook = services.export_xlsx(services.build_report(*today_range()))

    sheet = workbook["ანგარიში"]
    assert sheet.cell(row=_first_revenue_row(sheet), column=1).value == "დისტრიბუცია"


def test_every_column_is_wide_enough_to_read(completed_order):
    """openpyxl defaults every column to eight characters, which renders
    `დასრულებული შეკვეთები` as `დასრულ` — the file looks broken before anybody
    checks a number."""
    workbook = services.export_xlsx(services.build_report(*today_range()))

    for sheet in workbook.worksheets:
        assert sheet.column_dimensions["A"].width >= 16, sheet.title
        assert sheet.column_dimensions["B"].width >= 16, sheet.title


def test_br33_reports_are_manager_only(api, oils_picker):
    from tests.test_api import sign_in

    sign_in(api, "gio", "picker-pass-1")
    assert api.get("/api/manager/reports").status_code == 403
