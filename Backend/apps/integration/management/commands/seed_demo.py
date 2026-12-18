"""Every state a screen has to render, built through the real services.

`seed` gives you a warehouse. This gives you a warehouse **with something wrong
with it** — a shortage, a missing barcode, a shared article, a shelf full of
returns — because a screen that has only ever been seen in its happy state has
not really been seen at all. Nine of the defects in doc 06 §5 were found by a
person opening a screen, and every one of them needed data that `seed` alone
does not produce.

It is also what doc 06 §7a step 7 asks for: a written test plan walked end to
end, in Georgian, through **every documented state — loading, empty, error,
offline, permission-denied**. This is the data half of that.

**Everything here goes through the services**, never through `objects.create`
on a state the warehouse could not reach. A hand-built row can express a
position that is pending with no holder, or an order completed with a line
still open, and then a screen gets blamed for rendering something the system
would never produce. Slower to write, and the only version worth trusting.

    uv run manage.py seed --with-catalog
    uv run manage.py seed_demo

Safe to repeat: every order is keyed on its document number, so a second run
updates rather than duplicates (BR-81). The picking it performs is not repeated,
because those positions are no longer vacant.
"""

from __future__ import annotations

import io
import uuid
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import User
from apps.accounts.services import clock_in
from apps.catalog.models import Article, Barcode, Department
from apps.catalog.services import upsert_article
from apps.common.errors import WmsError
from apps.common.timeutils import now
from apps.integration.onec import OneCOrder, OneCOrderLine, OneCProduct
from apps.orders.models import Order, Position, PositionStatus, Priority
from apps.orders.services import apply_order_payload, assign_order, set_priority
from apps.picking import services as picking
from apps.returns import services as returns
from apps.returns.models import FlawedSource

TODAY = None  # filled in `handle`, so every order lands on one business day


def _line(article: str, name: str, price: str, qty: int, *, discount="0.00") -> OneCOrderLine:
    """Price before quantity, so the product tuples below unpack straight into it."""
    gross = Decimal(price) * qty - Decimal(discount)
    return OneCOrderLine(
        article=article,
        name=name,
        quantity=qty,
        unit_price_gross=price,
        discount=discount,
        amount_net=f"{gross:.2f}",
    )


def _photo():
    """A real JPEG, because BR-29 requires one and the resize actually runs.

    An uploaded file, not a bare buffer: the service checks `.size` against the
    10 MB ceiling before it opens anything, which a `BytesIO` cannot answer.
    """
    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (1800, 1100), (150, 40, 40)).save(buffer, format="JPEG")
    return SimpleUploadedFile("IMG_4471.jpg", buffer.getvalue(), content_type="image/jpeg")


class Command(BaseCommand):
    help = "Fill a seeded warehouse with every order, discrepancy and return state."

    def handle(self, *args, **options):
        global TODAY
        TODAY = now().date()

        self.people = {u.username: u for u in User.objects.all()}
        if "lasha" not in self.people:
            self.stderr.write("Run `manage.py seed --with-catalog` first.")
            return

        self.manager = self.people["lasha"]
        self.oils = self.people["gio"]
        self.parts = self.people["marco"]

        self._catalogue_gaps()
        self._orders()
        self._picking()
        self._discrepancies()
        self._returns()
        self._report()

    # ------------------------------------------------------------------
    # Products the ordinary catalogue does not contain
    # ------------------------------------------------------------------

    def _catalogue_gaps(self) -> None:
        """Three products that exist to make a screen show its worst state."""

        # R-10 / BR-61: no barcode, so any position naming it is unpickable and
        # the manager hears about it the moment an order arrives.
        upsert_article(
            OneCProduct(
                article="NOBAR-77",
                name="GATES - წელა - VW PASSAT",
                unit_price=Decimal("64.0000"),
            )
        )

        # BR-36: never reviewed, so it sits in the parts queue on a default
        # nobody has confirmed — and it is an oil, which is the whole point.
        upsert_article(
            OneCProduct(
                article="UNREV-12",
                name="LIQUI MOLY - 5W30 - LONGTIME - 5ლ",
                unit_price=Decimal("96.0000"),
            )
        )

        # BR-89: 1C renumbered this one and the barcodes stayed on the old
        # number, which is exactly the shape a manager has to resolve.
        old, _ = upsert_article(
            OneCProduct(article="OLD-450", name="SHELL - HELIX - 5W30 - 4ლ")
        )
        Barcode.objects.get_or_create(
            barcode="4770000000451", defaults={"article": old, "multiplier": 1}
        )
        upsert_article(OneCProduct(article="NEW-450", name="SHELL - HELIX - 5W30 - 4ლ"))

        Article.objects.filter(pk__in=["GATES~NOBAR-77", "SHELL~OLD-450"]).update(
            department=Department.PARTS, department_reviewed=True
        )
        self.stdout.write("Catalogue: a barcode gap, an unreviewed oil, a renumbered pair")

    # ------------------------------------------------------------------
    # Orders — one of every shape doc 01 describes
    # ------------------------------------------------------------------

    def _order(self, number: str, lines, **kwargs) -> Order:
        return apply_order_payload(
            OneCOrder(
                doc_year=2026,
                doc_number=number,
                order_date=TODAY,
                customer_name=kwargs.pop("customer_name", "შპს ავტოპარტი"),
                customer_code=kwargs.pop("customer_code", "400000001"),
                sales_agent=kwargs.pop("sales_agent", "გიორგი ფიფია"),
                driver_name=kwargs.pop("driver_name", "ლაშა ტესტაძე"),
                comment=kwargs.pop("comment", None),
                lines=lines,
            )
        )

    def _orders(self) -> None:
        OIL = ("151776", "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ", "150.0000")
        OIL2 = ("151780", "MOBIL - 10W40 - SUPER 2000 X1 - 12X1ლ", "38.5000")
        FILTER = ("FOF-10091", "AMC - ფილტრი ზეთის - MB CLS", "18.4000")
        # Names must match the catalogue exactly: a different spelling here is a
        # different brand and therefore a different product (BR-90), which is how
        # this file once invented a second MICHELIN tyre under one article.
        TYRE = ("TYR-1955", "MICHELIN - საბურავი - 195/65 R15", "268.0000")
        JAPKO = ("1234", "JAPKO - სამუხრუჭე ხუნდი - წინა", "42.0000")
        FEBI = ("1234", "FEBI - სამუხრუჭე ხუნდი - წინა", "55.0000")

        # BR-07: a sales agent containing `მაღაზია` and **no driver** is a shop
        # order, and BR-09 keeps it out of every group.
        self._order(
            "99010",
            [_line(*OIL2, 4), _line(*FILTER, 2)],
            customer_name="ირაკლი შანიძე",
            customer_code="01000000001",
            sales_agent="მაღაზია1",
            driver_name=None,
        )

        # BR-09, BR-10, BR-50: three distributor orders, one customer, one
        # Tbilisi day. The picker sees one grouped task; each keeps its own
        # identity in 1C (BR-11).
        for number, lines in (
            ("99020", [_line(*OIL, 2)]),
            ("99021", [_line(*FILTER, 6)]),
            ("99022", [_line(*TYRE, 2), _line(*OIL2, 3)]),
        ):
            self._order(
                number,
                lines,
                customer_name="შპს ვოლტი",
                customer_code="400000001",
                driver_name="ლაშა ტესტაძე",
            )

        # BR-12: oils, parts and `ორივე` on one order, so it appears in both
        # team queues and BR-48 needs all of them to finish it.
        mixed = self._order(
            "99030",
            [_line(*OIL, 3), _line(*FILTER, 4), _line(*TYRE, 1)],
            customer_name="შპს ტექსერვისი",
            customer_code="205000123",
            driver_name="ოთარ ნოზაძე",
        )
        set_priority(mixed, Priority.URGENT, actor=self.manager)  # BR-08, BR-71

        # BR-61: one line names a product with no barcode. The order loads; that
        # position cannot be claimed, and the manager was told on arrival.
        self._order(
            "99040",
            [_line(*OIL2, 2), _line("NOBAR-77", "GATES - წელა - VW PASSAT", "64.0000", 1)],
            customer_name="ნინო მაისურაძე",
            customer_code="000000001",
            driver_name="დავით ქურდაძე",
        )

        # BR-90: both manufacturers of one part number on one order. Ordinary,
        # and refused outright while the article alone was the key.
        #
        # There is deliberately **no third line without a brand**. One was here,
        # and the user was right to object: the client always names the manufacturer
        # first, so a demo row lacking one shows a state the warehouse does not
        # produce. The code still handles it — see `resolve_product` — but
        # inventing it here made a correct catalogue look wrong.
        self._order(
            "99050",
            [_line(*JAPKO, 2), _line(*FEBI, 3)],
            customer_name="შპს ავტოპარტი",
            driver_name="ლაშა ტესტაძე",
        )

        # BR-41, BR-44: a line discount, and a hand-agreed price in the comment.
        # Displayed, never parsed — doc 01 D-8.
        self._order(
            "99060",
            [_line(*OIL, 5, discount="60.00"), _line(*TYRE, 1)],
            customer_name="ლევან ბერიძე",
            customer_code="01019087654",
            driver_name="ოთარ ნოზაძე",
            comment="/ფასი 750/",
        )

        # These three are picked, held and reduced further down.
        self._order("99070", [_line(*OIL2, 2)], customer_name="შპს ვოლტი")
        self._order("99080", [_line(*OIL, 4), _line(*FILTER, 3)], customer_name="შპს ვოლტი")
        self._order("99090", [_line(*FILTER, 2)], customer_name="შპს ტექსერვისი")
        self._order("99100", [_line(*OIL, 4), _line(*FILTER, 2)], customer_name="შპს ავტოპარტი")

        # BR-63: 1C deletes explicitly. Silence never means cancelled.
        self._order("99110", [_line(*OIL2, 1)], customer_name="ნინო მაისურაძე")

        self.stdout.write("Orders: shop, grouped, urgent-mixed, catalogue gap, shared article,")
        self.stdout.write("        discounted, and four staged for picking")

    # ------------------------------------------------------------------
    # Work in progress — claimed, part-picked, finished
    # ------------------------------------------------------------------

    def _pick(self, user, position: Position, barcode: str, times: int = 1) -> None:
        picking.claim_position(user, position.pk)
        for _ in range(times):
            picking.record_scan(user, position.pk, barcode, str(uuid.uuid4()))

    def _picking(self) -> None:
        for picker in (self.oils, self.parts):
            try:
                clock_in(picker)  # BR-70: nothing is claimable off shift
            except WmsError:
                pass

        oil_code = Barcode.objects.filter(article_id="MOBIL~151776", multiplier=1).first()
        oil2_code = Barcode.objects.filter(article_id="MOBIL~151780", multiplier=1).first()
        filter_code = Barcode.objects.filter(article_id="AMC~FOF-10091", multiplier=1).first()

        # A finished order, so the **past** tab and the report have something in
        # them. BR-05 queues the event for 1C as the last position closes.
        done = Order.objects.get(doc_number="99070")
        position = done.positions.first()
        if position.status == PositionStatus.VACANT:
            self._pick(self.oils, position, oil2_code.barcode, times=2)

        # Part-picked and **still held**, which is the yellow a manager sees on
        # the floor view and the lock notice a colleague sees (BR-01).
        busy = Order.objects.get(doc_number="99080")
        held = busy.positions.filter(article_id="MOBIL~151776").first()
        if held.status == PositionStatus.VACANT:
            self._pick(self.oils, held, oil_code.barcode, times=2)  # 2 of 4

        # BR-13, BR-74: assigned to one picker, so it leaves everybody else's
        # list rather than showing as work they may look at and not take.
        assigned = Order.objects.get(doc_number="99090")
        assign_order(assigned, self.parts, actor=self.manager)

        # Flow 7: 1C cuts a line a picker has already collected, and the units
        # in their hands become a return-to-shelf task.
        reduced = Order.objects.get(doc_number="99100")
        line_position = reduced.positions.filter(article_id="AMC~FOF-10091").first()
        if line_position.status == PositionStatus.VACANT:
            self._pick(self.parts, line_position, filter_code.barcode, times=2)
        self._order(
            "99100",
            [_line("151776", "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ", "150.0000", 4)],
            customer_name="შპს ავტოპარტი",
        )

        # BR-63 again: the explicit delete, with nothing collected against it.
        from apps.orders.services import delete_order

        delete_order(2026, "99110")

        self.stdout.write("Picking: one order finished, one held mid-pick, one assigned,")
        self.stdout.write("         one reduced into a return-to-shelf task, one deleted")

    # ------------------------------------------------------------------
    # Discrepancies — BR-15, BR-16, BR-18
    # ------------------------------------------------------------------

    def _discrepancies(self) -> None:
        """Two of each kind: one waiting for a manager, one already forwarded.

        The pair matters. Forwarding is what reaches 1C (BR-16), and a queue
        holding only forwarded rows never shows the state a manager acts on.
        """
        oils_open = (
            Position.objects.filter(
                status=PositionStatus.VACANT, department=Department.OILS
            )
            .exclude(order__doc_number__in=["99070", "99080"])
            .order_by("pk")
        )
        parts_open = Position.objects.filter(
            status=PositionStatus.VACANT, department=Department.PARTS
        ).order_by("pk")

        # **Not the two pickers who are mid-pick.** BR-02 lets a picker hold at
        # most one position, and `_picking` deliberately leaves `gio` holding
        # one — so every claim here would have been refused and skipped, which
        # is exactly what happened the first time: four shortages and not one
        # *not found* in the whole database.
        spare_oils = self.people["levan"]
        spare_parts = self.people["dato"]
        for picker in (spare_oils, spare_parts):
            try:
                clock_in(picker)
            except WmsError:
                pass

        made = []
        for user, queue, kind in (
            (spare_oils, list(oils_open[:2]), "not_found"),
            (spare_parts, list(parts_open[:2]), "insufficient"),
        ):
            for position in queue:
                try:
                    picking.claim_position(user, position.pk)
                except WmsError as refused:
                    # Never silently: a skipped claim once left this whole
                    # command producing no `not found` rows at all, and the
                    # summary line still read as though it had worked.
                    self.stderr.write(
                        f"  skipped position {position.pk}: {refused.code}"
                    )
                    continue
                if kind == "not_found":
                    # BR-15: the shelf is empty where it should not be.
                    result = picking.report_not_found(user, position.pk)
                else:
                    # BR-18: fewer on the shelf than the order asks for.
                    found = max(1, position.qty_required - 1)
                    result = picking.report_insufficient(user, position.pk, found)
                made.append(result["issueId"])

        # BR-16: a comment is mandatory, and only a manager's forward reaches
        # 1C. Half stay open so the queue shows both sides of BR-87.
        for issue_id in made[::2]:
            picking.forward_discrepancy(
                issue_id,
                "შემოწმებულია. ხაზი შეამცირეთ ან წაშალეთ.",
                actor=self.manager,
            )

        self.stdout.write(f"Discrepancies: {len(made)} raised, {len(made[::2])} forwarded to 1C")

    # ------------------------------------------------------------------
    # Returns and damaged goods — BR-26, BR-29, BR-30, BR-56, BR-57
    # ------------------------------------------------------------------

    def _returns(self) -> None:
        # BR-26: a good customer return goes back on a shelf, and 1C is told
        # when it gets there rather than when it reaches the counter.
        returns.record_good_return(
            self.parts,
            article_id="AMC~FOF-10091",
            qty=2,
            customer_name="შპს ვოლტი",
            notes="შეფუთვა დაუზიანებელია",
        )

        # BR-30: found on a shelf, so writing it off **does** reduce 1C's stock.
        shelf = returns.record_flawed(
            self.oils,
            article_id="MOBIL~151776",
            qty=1,
            reason="ბოთლი გატეხილია",
            photo=_photo(),
            source=FlawedSource.SHELF_FOUND,
        )

        # BR-30 again, the other way: a customer return left stock when it sold,
        # so nothing is deducted for it. Same register, different consequence.
        returns.record_flawed(
            self.parts,
            article_id="AMC~FOF-10091",
            qty=1,
            reason="დაზიანებული ფილტრი, კლიენტმა დააბრუნა",
            photo=_photo(),
            source=FlawedSource.CUSTOMER_RETURN,
        )

        # One already written off (BR-56, D-12: write-off is the only outcome),
        # so the register shows a closed row beside the open ones.
        second = returns.record_flawed(
            self.oils,
            article_id="MOBIL~151780",
            qty=2,
            reason="ეტიკეტი ჩამოშლილია, შტრიხკოდი არ იკითხება",
            photo=_photo(),
            source=FlawedSource.SHELF_FOUND,
        )
        returns.write_off(second.pk, "ჩამოწერილია. 1C-ს ეცნობა.", actor=self.manager)

        self.stdout.write(
            f"Returns: 1 good return, 3 flawed records ({shelf.pk} awaiting a decision), 1 written off"
        )

    # ------------------------------------------------------------------

    def _report(self) -> None:
        from apps.picking.models import Discrepancy, ReturnToShelfTask
        from apps.returns.models import FlawedItem, GoodReturn

        self.stdout.write("")
        self.stdout.write(
            self.style.SUCCESS(
                f"Orders {Order.objects.filter(is_deleted=False).count()} active "
                f"(+{Order.objects.filter(is_deleted=True).count()} deleted) · "
                f"positions {Position.objects.count()} · "
                f"discrepancies {Discrepancy.objects.count()} · "
                f"return tasks {ReturnToShelfTask.objects.count()} · "
                f"good returns {GoodReturn.objects.count()} · "
                f"flawed {FlawedItem.objects.count()}"
            )
        )
