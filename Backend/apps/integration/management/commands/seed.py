"""`manage.py seed` — doc 03 §11.

One manager with a forced password change, three oils and five parts pickers
matching the real team shape, and in development a `FakeOneCClient` catalog and
order set.

Idempotent: run it twice and nothing duplicates.

It lives in `integration` rather than in `accounts` because it seeds the whole
system — users, catalog, and a fake 1C order set — and `integration` sits at the
top of the dependency stack. Hosting it in `accounts` would make the foundation
app import `catalog`, `orders`, and `integration`, which is exactly backwards.
The command name is unchanged: Django finds it in any installed app.
"""


from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import Role, Team, User
from apps.catalog.models import Article, Barcode
from apps.catalog.services import upsert_article
from apps.integration.fake_onec import FAKE_PRODUCTS, FakeOneCClient
from apps.integration.onec import order_from_payload
from apps.integration.services import fetch_barcodes_for
from apps.orders.services import apply_order_payload

MANAGER = ("lasha", "Lasha")
OILS_PICKERS = [
    ("gio", "გიორგი კ."),
    ("levan", "ლევან ბ."),
    ("saba", "საბა თ."),
]
PARTS_PICKERS = [
    ("marco", "Marco Rossi"),
    ("dato", "დათო ჩ."),
    ("ana", "ანა გ."),
    ("zura", "ზურა მ."),
    ("nika", "ნიკა ს."),
]


class Command(BaseCommand):
    help = "Create the starting accounts, and optionally a fake 1C catalog and orders."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            default="change-me-2026",
            help="Initial password for every seeded account.",
        )
        parser.add_argument(
            "--with-catalog",
            action="store_true",
            help="Also import the fake 1C catalog and give every article a barcode.",
        )
        parser.add_argument(
            "--orders", type=int, default=0, help="Generate this many fake 1C orders."
        )

    @transaction.atomic
    def handle(self, *args, **options):
        password = options["password"]

        created = 0
        created += self._account(MANAGER, Role.MANAGER, None, password)
        for account in OILS_PICKERS:
            created += self._account(account, Role.PICKER, Team.OILS, password)
        for account in PARTS_PICKERS:
            created += self._account(account, Role.PICKER, Team.PARTS, password)

        self.stdout.write(self.style.SUCCESS(f"Accounts: {created} created, password '{password}'"))

        if options["with_catalog"]:
            self._seed_catalog()
        if options["orders"]:
            self._seed_orders(options["orders"])

    def _account(self, account, role: str, team: str | None, password: str) -> int:
        username, full_name = account
        if User.objects.filter(username=username).exists():
            return 0
        first, _, last = full_name.partition(" ")
        user = User(
            username=username,
            first_name=first,
            last_name=last,
            role=role,
            team=team,
            # A seeded password is a known password. It must not survive
            # the first sign-in.
            must_change_password=True,
        )
        user.set_password(password)
        user.save()
        return 1

    def _seed_catalog(self) -> None:
        """The fake catalog, with a realistic spread of pack sizes.

        Departments come from the fake data rather than the BR-36 default, so a
        seeded system has a sensible routing table to pick against — the
        unreviewed list is exercised by orders arriving later, not by the seed.
        """

        # BR-90: keyed on the article number, because that is what the fake
        # catalogue lists. Looking it up by `article.pk` — the product key —
        # missed every row and quietly seeded the whole warehouse as `parts`.
        departments = {article: dept for article, _n, _p, dept in FAKE_PRODUCTS}

        client = FakeOneCClient()
        keys = []
        for product in client.get_catalog():
            article, _created = upsert_article(product)
            department = departments.get(article.article, "parts")
            Article.objects.filter(pk=article.pk).update(
                department=department, department_reviewed=True
            )
            keys.append(article.pk)

        # BR-37: the barcodes come from 1C — here the fake one — through the
        # same call production makes, rather than being invented on the side.
        # `store_barcodes` updates a code it already holds, so a second run
        # changes nothing.
        fetch_barcodes_for(keys, client=client)

        self.stdout.write(
            self.style.SUCCESS(
                f"Catalog: {Article.objects.count()} articles, {Barcode.objects.count()} barcodes"
            )
        )

    def _seed_orders(self, count: int) -> None:
        import random

        from apps.orders.models import Order

        # `generate_order` always mints a new document and bumps `next_number`
        # in `fake_1c.json`. Running with `--orders 3` on every container start
        # (the demo default) used to add three more each time, despite this
        # command promising to be safe to repeat.
        existing = Order.objects.filter(external_guid__startswith="fake-").count()
        needed = max(0, count - existing)
        if needed == 0:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Orders: {existing} fake orders already present, nothing to add"
                )
            )
            return

        client = FakeOneCClient()
        rng = random.Random(20260818)
        for _ in range(needed):
            payload = client.generate_order(rng)
            apply_order_payload(order_from_payload(payload))

        self.stdout.write(
            self.style.SUCCESS(
                f"Orders: {needed} generated from the fake 1C "
                f"({existing + needed} fake in total)"
            )
        )
