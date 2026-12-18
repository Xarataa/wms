"""The manager's report. BR-33, BR-42, BR-43, doc 01 §"Reports".

Business rules live here and nowhere else (doc 02 §4).

Every amount is computed from the **price snapshot on each position** (BR-42),
never from live catalog prices, so a report issued last month reads the same
today even after 1C repriced the product.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.db.models import Sum

from apps.catalog.models import split_product_key
from apps.common.money import to_cents, vat_of
from apps.common.timeutils import business_day_bounds
from apps.orders.models import Channel, Order, OrderStatus, Position, PositionStatus
from apps.returns.models import FlawedItem, FlawedSource, FlawedStatus, GoodReturn


def _range_bounds(from_day: date, to_day: date):
    start, _ = business_day_bounds(from_day)
    _, end = business_day_bounds(to_day)
    return start, end


def build_report(from_day: date, to_day: date) -> dict:
    """The whole report, in one pass per section.

    Scoped to orders **completed** in the range, because that is what the 1C
    printout it reconciles against counts.
    """
    start, end = _range_bounds(from_day, to_day)

    completed = Order.objects.filter(
        status=OrderStatus.COMPLETED, is_deleted=False, completed_at__gte=start,
        completed_at__lt=end,
    )
    positions = Position.objects.filter(
        order__in=completed, status=PositionStatus.COMPLETED
    ).select_related("order")

    items_sold = positions.aggregate(total=Sum("qty_picked"))["total"] or 0

    buckets = _revenue_buckets(positions)
    revenue = _revenue_rows(buckets)

    return {
        "from": from_day.isoformat(),
        "to": to_day.isoformat(),
        "completedOrders": completed.count(),
        "itemsSold": int(items_sold),
        "revenueByChannel": revenue,
        # The bottom line, added here rather than on the screen.
        #
        # Doc 05 §3.10 requires the figures to reconcile line-for-line against a
        # 1C printout, and a manager reconciling one reads the total first. It
        # is summed from the same rows, in the same decimal arithmetic, because
        # a total added up in a browser eventually disagrees with the exported
        # spreadsheet over identical data — and the disagreement is what a
        # manager notices, not the cause.
        "totals": _totals(buckets),
        # BR-88, and the question the report could not answer.
        #
        # A manually completed position counts as sold, which is correct — the
        # units did leave the warehouse. But until this figure existed the
        # report could not answer "how much of last month went out **without
        # being scanned**", and somebody was always going to ask. It is not a
        # queue to work through: it is a number that should stay near zero,
        # because a run of them means the scanner, the labels or the catalogue
        # is failing and the warehouse is working around it one phone call at a
        # time (doc 01 BR-88).
        "manuallyCompleted": _manually_completed(positions),
        "movements": _movements(positions, start, end),
    }


def _manually_completed(positions) -> dict:
    """BR-88: what left the warehouse on a manager's authority, not a scan.

    Both numbers, because they answer different questions. Positions is how
    often the warehouse had to work around its own barcodes; units is how much
    of the sales figure above rests on somebody's word rather than a scan.
    """
    manual = positions.filter(manually_completed_by__isnull=False)
    return {
        "positions": manual.count(),
        "units": int(manual.aggregate(total=Sum("qty_picked"))["total"] or 0),
    }


def _totals(buckets: dict) -> dict:
    """BR-43: post-discount and VAT-inclusive, with the VAT part named.

    **Summed from the raw amounts, not from the rows on screen.** It used to add
    up the per-channel figures after each had been rounded to cents, so the
    total could disagree with the same positions added directly — by a tetri per
    channel, in whichever direction the rounding fell. Doc 05 §3.10 asks these
    figures to reconcile line-for-line against a 1C printout, and a bottom line
    that does not match its own column is exactly what a manager notices.

    Rounding happens once, here, on the sum.
    """
    net = sum(buckets.values(), Decimal("0"))
    return {"net": str(to_cents(net)), "vat": str(vat_of(net))}


def _revenue_buckets(positions) -> dict[tuple[str, str | None], Decimal]:
    """Net revenue per channel and driver, unrounded.

    Kept apart from the rows it renders so the total can be summed from these
    exact amounts rather than from their rounded printings.
    """
    buckets: dict[tuple[str, str | None], Decimal] = {}
    for position in positions:
        # `amount_net` is already post-discount and VAT-inclusive, matching the
        # `სულ:` line of the 1C document.
        key = (
            position.order.channel,
            position.order.driver_name if position.order.channel == Channel.DISTRIBUTOR else None,
        )
        buckets[key] = buckets.get(key, Decimal("0")) + position.amount_net
    return buckets


def _revenue_rows(buckets: dict) -> list[dict]:
    """BR-43: post-discount, VAT-inclusive, with VAT shown separately.

    Distributor rows break out by driver, because that is how the truck is
    reconciled; shop is a single row (BR-09 — shop orders never group).
    """
    rows = []
    ordered = sorted(buckets.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))
    for (channel, driver), net in ordered:
        row = {"channel": channel, "net": str(to_cents(net)), "vat": str(vat_of(net))}
        if driver:
            row["driverName"] = driver
        rows.append(row)
    return rows


def _product_fields(key: str) -> dict[str, str]:
    """BR-90: a movement row names a product the way a person reads one.

    `key` so a screen can link to the product, and brand and article apart
    because that is what a manager reconciling against a 1C document is looking
    at. The key alone would put `MOBIL~151776` in a spreadsheet column headed
    "article", where it matches nothing anybody can search for.
    """
    brand, article = split_product_key(key)
    return {"key": key, "brand": brand, "article": article}


def _movements(positions, start, end) -> list[dict]:
    """The line-by-line audit: quantity sent, returned good, and flawed."""
    sent: dict[str, dict] = {}
    for position in positions:
        row = sent.setdefault(
            position.article_id,
            {
                **_product_fields(position.article_id),
                "itemName": position.line_name,
                "qtySent": 0,
                "qtyReturnedGood": 0,
                "qtyFlawed": 0,
            },
        )
        row["qtySent"] += position.qty_picked

    good = (
        GoodReturn.objects.filter(scanned_at__gte=start, scanned_at__lt=end)
        .values("article_id", "item_name")
        .annotate(total=Sum("qty"))
    )
    for entry in good:
        row = sent.setdefault(
            entry["article_id"],
            {
                **_product_fields(entry["article_id"]),
                "itemName": entry["item_name"],
                "qtySent": 0,
                "qtyReturnedGood": 0,
                "qtyFlawed": 0,
            },
        )
        row["qtyReturnedGood"] += int(entry["total"] or 0)

    # **A cleared report is not damage, and this column used to say it was.**
    #
    # `not_flawed` is a correction rather than a disposal (§3), so a unit a
    # manager has looked at and called sellable never was damaged — the report
    # was. Counting it here left the audit disagreeing with itself in two
    # directions at once: the damaged column carried a unit that is on a shelf,
    # and — since BR-93 — 1C had been told that same unit is sellable stock
    # while this report still called it a write-off candidate.
    #
    # **Yes, this changes a figure for a day already past**, when the decision
    # comes days after the report. That is what a correction is for. The
    # alternative is a permanent record of damage that everybody involved agrees
    # did not exist.
    flawed = (
        FlawedItem.objects.filter(reported_at__gte=start, reported_at__lt=end)
        .exclude(status=FlawedStatus.NOT_FLAWED)
        .values("article_id", "item_name")
        .annotate(total=Sum("qty"))
    )
    for entry in flawed:
        row = sent.setdefault(
            entry["article_id"],
            {
                **_product_fields(entry["article_id"]),
                "itemName": entry["item_name"],
                "qtySent": 0,
                "qtyReturnedGood": 0,
                "qtyFlawed": 0,
            },
        )
        row["qtyFlawed"] += int(entry["total"] or 0)

    # And the other half: a cleared **customer return** is a good return that
    # took two people and three days to establish. It has no `GoodReturn` row —
    # the picker called it damaged, so none was ever written — but BR-93 credits
    # 1C's stock for it when it is shelved, and a movement audit that disagrees
    # with what 1C was told is worth less than no audit.
    #
    # Counted on the day it **arrived**, not the day it was cleared, so the unit
    # lands in exactly one column on the day it physically crossed the counter —
    # which is the same day `qtySent` and the good returns above are keyed on.
    #
    # A cleared **shelf-found** unit is deliberately in neither column: nothing
    # came back from anywhere, and it went to the shelf it was taken from.
    cleared = (
        FlawedItem.objects.filter(
            reported_at__gte=start,
            reported_at__lt=end,
            status=FlawedStatus.NOT_FLAWED,
            source=FlawedSource.CUSTOMER_RETURN,
        )
        .values("article_id", "item_name")
        .annotate(total=Sum("qty"))
    )
    for entry in cleared:
        row = sent.setdefault(
            entry["article_id"],
            {
                **_product_fields(entry["article_id"]),
                "itemName": entry["item_name"],
                "qtySent": 0,
                "qtyReturnedGood": 0,
                "qtyFlawed": 0,
            },
        )
        row["qtyReturnedGood"] += int(entry["total"] or 0)

    return sorted(sent.values(), key=lambda r: r["article"])


# --------------------------------------------------------------------------
# Exports — BR-43
# --------------------------------------------------------------------------


def export_xlsx(report: dict):
    """The same numbers as the JSON, in the shape a manager pastes into 1C."""
    from openpyxl import Workbook
    from openpyxl.styles import Border, Font, Side

    workbook = Workbook()

    summary = workbook.active
    summary.title = "ანგარიში"

    _title(summary, "A1", "ანგარიში")
    summary["A2"] = "პერიოდი"
    summary["B2"] = f"{report['from']} — {report['to']}"

    summary["A4"] = "დასრულებული შეკვეთები"
    summary["B4"] = report["completedOrders"]
    summary["A5"] = "გაყიდული ერთეულები"
    summary["B5"] = report["itemsSold"]
    # BR-88, on the sheet as well as the screen. A figure that exists in one
    # and not the other is how a manager comes to distrust both — this report
    # has already been caught by a count and a list disagreeing (doc 06 §5).
    summary["A6"] = "სკანირების გარეშე (ერთეული)"
    summary["B6"] = report["manuallyCompleted"]["units"]
    summary["A7"] = "სკანირების გარეშე (პოზიცია)"
    summary["B7"] = report["manuallyCompleted"]["positions"]
    summary["A8"] = "ჯამი (დღგ-ით)"
    _money(summary, "B8", report["totals"]["net"])
    summary["A9"] = "მათ შორის დღგ"
    _money(summary, "B9", report["totals"]["vat"])
    for cell in ("A4", "A5", "A6", "A7", "A8", "A9"):
        summary[cell].font = Font(bold=False)
    summary["A8"].font = Font(bold=True)
    summary["B8"].font = Font(bold=True)

    _title(summary, "A11", "შემოსავალი არხებისა და მძღოლების მიხედვით")
    _header(summary, 12, ["არხი", "მძღოლი", "თანხა (დღგ-ით)", "მათ შორის დღგ"])

    line = 13
    for row in report["revenueByChannel"]:
        summary.cell(row=line, column=1, value=CHANNEL_LABELS.get(row["channel"], row["channel"]))
        summary.cell(row=line, column=2, value=row.get("driverName", ""))
        _money(summary, f"C{line}", row["net"])
        _money(summary, f"D{line}", row["vat"])
        line += 1

    # The same bottom line the screen shows, so the two cannot disagree.
    summary.cell(row=line, column=1, value="ჯამი").font = Font(bold=True)
    _money(summary, f"C{line}", report["totals"]["net"], bold=True)
    _money(summary, f"D{line}", report["totals"]["vat"], bold=True)
    top = Side(style="thin")
    for column in range(1, 5):
        summary.cell(row=line, column=column).border = Border(top=top)

    _widths(summary, [26, 22, 18, 18])
    summary.freeze_panes = "A13"

    movements = workbook.create_sheet("მოძრაობა")
    _title(movements, "A1", "მოძრაობა პროდუქტების მიხედვით")
    _header(
        movements,
        2,
        ["ბრენდი", "არტიკული", "დასახელება", "გაცემული", "დაბრუნებული (ვარგისი)", "წუნდებული"],
    )
    for index, row in enumerate(report["movements"], start=3):
        movements.cell(row=index, column=1, value=row["brand"])
        movements.cell(row=index, column=2, value=row["article"])
        movements.cell(row=index, column=3, value=row["itemName"])
        movements.cell(row=index, column=4, value=row["qtySent"])
        movements.cell(row=index, column=5, value=row["qtyReturnedGood"])
        movements.cell(row=index, column=6, value=row["qtyFlawed"])

    _widths(movements, [16, 16, 46, 12, 22, 12])
    movements.freeze_panes = "A3"

    for sheet in (summary, movements):
        # Printing from Excel is how most of these reach paper, and a sheet that
        # spills onto a second page column-wise is unreadable.
        sheet.page_setup.orientation = "portrait"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True

    return workbook


# --------------------------------------------------------------------------
# Spreadsheet formatting
#
# Written out rather than left to openpyxl's defaults, because the default is a
# grid of clipped Georgian: every column is eight characters wide, so
# `დასრულებული შეკვეთები` renders as `დასრულ` and the file reads as broken
# before anybody looks at a number.
# --------------------------------------------------------------------------

CHANNEL_LABELS = {"shop": "მაღაზია", "distributor": "დისტრიბუცია"}

#: Two decimal places with a thousands separator, and **a real number**, not
#: text. A manager will select a column and expect Excel to total it; a column
#: of strings sums to zero and looks like the report is wrong.
MONEY_FORMAT = "#,##0.00"


def _title(sheet, cell: str, text: str) -> None:
    from openpyxl.styles import Font

    sheet[cell] = text
    sheet[cell].font = Font(bold=True, size=13)


def _header(sheet, row: int, labels: list[str]) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill

    fill = PatternFill("solid", fgColor="EEF2F7")
    for column, label in enumerate(labels, start=1):
        cell = sheet.cell(row=row, column=column, value=label)
        cell.font = Font(bold=True)
        cell.fill = fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)


def _money(sheet, cell: str, amount: str, *, bold: bool = False) -> None:
    """A decimal string becomes a number Excel can add up.

    `Decimal` rather than `float`: the value is written exactly as stored, so a
    figure in this file always matches the same figure on screen (doc 02 §5.1).
    """
    from openpyxl.styles import Font

    sheet[cell] = Decimal(amount)
    sheet[cell].number_format = MONEY_FORMAT
    if bold:
        sheet[cell].font = Font(bold=True)


def _widths(sheet, widths: list[int]) -> None:
    from openpyxl.utils import get_column_letter

    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width


def render_pdf(report: dict) -> bytes:
    """BR-43's print layout.

    WeasyPrint needs GTK libraries that are not present on every developer
    machine, so it is imported here rather than at module load: the JSON and
    spreadsheet outputs keep working where the PDF one cannot.
    """
    from django.template.loader import render_to_string

    html = render_to_string("reports/report.html", {"report": report})
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:  # missing package, or missing GTK
        # WeasyPrint is a declared dependency, so reaching here on the
        # deployed Linux VM means the GTK system libraries are missing, not the
        # package. On Windows they are not installed by pip at all.
        raise RuntimeError("PDF_RENDERER_UNAVAILABLE") from exc
    return HTML(string=html).write_pdf()
