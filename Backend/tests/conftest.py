"""Shared fixtures.

`django_db_setup` is overridden so the test database is a **real file**, not
`:memory:`. Doc 02 §10 requires it: in-memory SQLite does not reproduce the
locking behaviour that the BR-01 and BR-40 concurrency arguments rest on, so a
memory-backed suite would pass while the deployed system raced.
"""

import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings

from apps.accounts.models import Role, Team, User
from apps.catalog.models import Article, Barcode, Department
from apps.common.timeutils import now
from apps.integration.onec import OneCOrder, OneCOrderLine
from apps.orders.models import Order, Position


@pytest.fixture(scope="session")
def django_db_modify_db_settings(django_db_modify_db_settings_parallel_suffix):
    """Point the test database at a file on local disk (doc 02 §10, §11).

    Only `NAME` is replaced — Django fills the rest of the `TEST` dict with
    defaults at startup, and overwriting the whole dict loses them.

    **One file per run, named for the process.** It was one fixed path, which
    made two suites running at once impossible: they opened the same SQLite
    file, and every test touching the database failed with `database is locked`.
    That is not hypothetical — two sessions working in this repository at the
    same time hit it, and the second one's 781 errors were the first one's run,
    not a defect in anything.

    Worse, a run interrupted part-way leaves a `-wal` beside the file that
    nothing checkpoints, and every later run fails the same way until all three
    files are deleted by hand. A name that is unique per process means an
    abandoned one is simply garbage rather than a trap for the next person.

    The fixture asks for `django_db_modify_db_settings_parallel_suffix` and then
    overwrote the name it produced, which is the same bug one layer up: `pytest
    -n` workers would have collided too — that suffix separates workers inside
    one run, never two separate runs.

    **`--reuse-db` came out of `pyproject.toml` with this.** A new process is a
    new name is a file that does not exist, so nothing was ever going to be
    reused again and the flag would have sat there claiming otherwise. Building
    the database from migrations costs about two seconds against a suite that
    runs for ninety, and letting pytest-django create it also means it destroys
    it — so a run no longer leaves anything behind to accumulate or to wedge the
    next one.

    The `-wal` and `-shm` beside it are swept here, because Django removes the
    database it made and not the two files SQLite opened next to it.
    """
    import os

    from django.db import connections

    path = Path(settings.BASE_DIR) / f"test-wms.{os.getpid()}.sqlite3"
    settings.DATABASES["default"]["TEST"]["NAME"] = str(path)
    connections["default"].settings_dict["TEST"]["NAME"] = str(path)

    yield

    connections.close_all()
    for companion in (f"{path}-wal", f"{path}-shm"):
        Path(companion).unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def isolated_media(tmp_path, settings):
    """Keep test photos out of the project's media directory.

    BR-29 photos are real files, and the BR-79 purge test really deletes them,
    so the suite gets its own throwaway root rather than writing into the one a
    developer is running the app against.
    """
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
    return settings.MEDIA_ROOT


@pytest.fixture
def manager(db):
    user = User(username="nino", first_name="Nino", last_name="M.", role=Role.MANAGER)
    user.set_password("manager-pass-1")
    user.save()
    return user


@pytest.fixture
def second_manager(db):
    """A second manager, for the rules that are about there being only one.

    BR-86 makes closing an account the only way to remove somebody, so "is
    there another manager who can still sign in" is a question the service has
    to be able to answer — and a test with a single manager fixture cannot tell
    a guard that works from one that refuses everything.
    """
    user = User(username="tamar", first_name="Tamar", last_name="G.", role=Role.MANAGER)
    user.set_password("manager-pass-2")
    user.save()
    return user


@pytest.fixture
def oils_picker(db):
    user = User(username="gio", first_name="Giorgi", last_name="K.", role=Role.PICKER,
                team=Team.OILS)
    user.set_password("picker-pass-1")
    user.save()
    return user


@pytest.fixture
def second_oils_picker(db):
    user = User(username="levan", first_name="Levan", last_name="B.", role=Role.PICKER,
                team=Team.OILS)
    user.set_password("picker-pass-2")
    user.save()
    return user


@pytest.fixture
def parts_picker(db):
    user = User(username="marco", first_name="Marco", last_name="Rossi", role=Role.PICKER,
                team=Team.PARTS)
    user.set_password("picker-pass-3")
    user.save()
    return user


@pytest.fixture
def oil_article(db):
    article = Article.objects.create(
        article="151776",
        name="MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
        department=Department.OILS,
        department_reviewed=True,
        unit_price=Decimal("150.0000"),
    )
    # A single, a 4-pack, and a 12-box: BR-39 mixes them freely within a position.
    Barcode.objects.create(barcode="4620000000012", article=article, multiplier=1)
    Barcode.objects.create(barcode="4620000000029", article=article, multiplier=4)
    Barcode.objects.create(barcode="4620000000036", article=article, multiplier=12)
    return article


@pytest.fixture
def parts_article(db):
    article = Article.objects.create(
        article="FOF-10091",
        name="AMC - ფილტრი ზეთის - MB CLS",
        department=Department.PARTS,
        department_reviewed=True,
        unit_price=Decimal("18.4000"),
    )
    Barcode.objects.create(barcode="5901234123457", article=article, multiplier=1)
    Barcode.objects.create(barcode="5901234123464", article=article, multiplier=20)
    return article


@pytest.fixture
def order(db, oil_article):
    order = Order.objects.create(
        doc_year=2026,
        doc_number="10002",
        customer_code="01000000001",
        customer_name="ირაკლი შანიძე",
        channel="distributor",
        driver_name="ლაშა ტესტაძე",
        order_date=now().date(),
        business_date=now().date(),
        received_at=now(),
    )
    Position.objects.create(
        order=order,
        article=oil_article,
        line_name=oil_article.name,
        department=Department.OILS,
        qty_required=12,
        unit_price_gross=Decimal("150.0000"),
        discount=Decimal("60.00"),
        amount_net=Decimal("1740.00"),
    )
    return order


@pytest.fixture
def position(order):
    return order.positions.first()


@pytest.fixture
def clocked_in(oils_picker):
    from apps.accounts.services import clock_in

    clock_in(oils_picker)
    return oils_picker


@pytest.fixture
def api(db):
    """A DRF client that presents itself as an allowed host."""
    from rest_framework.test import APIClient

    client = APIClient(SERVER_NAME="localhost")
    return client


def onec_order(*, doc_number="10002", lines, driver_name="ლაშა ტესტაძე", **kwargs) -> OneCOrder:
    """Build a 1C payload the way the webhook would deliver it (doc 04 §7.1)."""
    return OneCOrder(
        doc_year=kwargs.pop("doc_year", 2026),
        doc_number=doc_number,
        order_date=kwargs.pop("order_date", now().date()),
        customer_name=kwargs.pop("customer_name", "ირაკლი შანიძე"),
        customer_code=kwargs.pop("customer_code", "01000000001"),
        guid=kwargs.pop("guid", None),
        sales_agent=kwargs.pop("sales_agent", "გიორგი ფიფია"),
        driver_name=driver_name,
        comment=kwargs.pop("comment", None),
        lines=lines,
    )


def line(article: str, name: str, quantity: int, *, price="150.0000", discount="0.00",
         net=None) -> OneCOrderLine:
    amount = net if net is not None else f"{Decimal(price) * quantity - Decimal(discount):.2f}"
    return OneCOrderLine(
        article=article,
        name=name,
        quantity=quantity,
        unit_price_gross=price,
        discount=discount,
        amount_net=amount,
    )


def new_uuid() -> str:
    return str(uuid.uuid4())
