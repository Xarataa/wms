"""Concurrency, against a real SQLite file. Doc 02 §8, §10.

These are the tests the whole SQLite argument rests on. They must never run
against `:memory:`, which does not reproduce SQLite's locking behaviour — a
memory-backed suite would pass while the deployed system raced. `conftest.py`
points the test database at a file for exactly this reason.

`django_db_serialized_rollback` is not used, and neither is the usual
transactional wrapper: each of these needs real, committed rows that a second
thread can see.
"""

import threading

import pytest
from django.db import connection, connections

from apps.accounts.models import Role, Team, User
from apps.catalog.models import Article, Barcode, Department
from apps.common.errors import WmsError
from apps.common.timeutils import now
from apps.orders.models import Order, Position, PositionStatus, Scan
from apps.picking import services
from tests.conftest import new_uuid


def _run_together(target, count: int):
    """Run `target(i)` in `count` threads and collect (result, error) pairs.

    Each thread closes its own database connection afterwards; Django opens one
    per thread and would otherwise leave them dangling against the file.
    """
    results: list = [None] * count
    barrier = threading.Barrier(count)

    def wrapped(index: int):
        try:
            barrier.wait()  # start as close to simultaneously as threads allow
            results[index] = ("ok", target(index))
        except Exception as exc:  # noqa: BLE001 — the failure *is* the result
            results[index] = ("error", exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=wrapped, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    return results


@pytest.fixture
def scenario(transactional_db):
    """Committed rows two threads can both see."""
    article = Article.objects.create(
        article="151776",
        name="MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
        department=Department.OILS,
        department_reviewed=True,
    )
    Barcode.objects.create(barcode="4620000000012", article=article, multiplier=1)
    Barcode.objects.create(barcode="4620000000029", article=article, multiplier=4)

    order = Order.objects.create(
        doc_year=2026,
        doc_number="10002",
        customer_name="ირაკლი შანიძე",
        channel="distributor",
        driver_name="ლაშა ტესტაძე",
        order_date=now().date(),
        business_date=now().date(),
        received_at=now(),
    )
    position = Position.objects.create(
        order=order,
        article=article,
        line_name=article.name,
        department=Department.OILS,
        qty_required=6,
    )

    pickers = []
    for index, username in enumerate(["gio", "levan", "saba", "nika"]):
        user = User(
            username=username,
            first_name=username.title(),
            role=Role.PICKER,
            team=Team.OILS,
        )
        user.set_password(f"pass-{index}-abcdef")
        user.save()
        from apps.accounts.services import clock_in

        clock_in(user)
        pickers.append(user)

    return {"order": order, "position": position, "article": article, "pickers": pickers}


def test_br01_two_pickers_claiming_one_position_exactly_one_wins(scenario):
    """The conditional UPDATE decides it, not a lock Django cannot take on SQLite."""
    position = scenario["position"]
    pickers = scenario["pickers"][:2]

    outcomes = _run_together(
        lambda index: services.claim_position(pickers[index], position.pk), 2
    )

    winners = [status for status, _ in outcomes].count("ok")
    assert winners == 1, outcomes

    losers = [value for status, value in outcomes if status == "error"]
    assert len(losers) == 1
    assert isinstance(losers[0], WmsError)
    assert losers[0].code == "POSITION_ALREADY_HELD"

    position.refresh_from_db()
    assert position.status == PositionStatus.PENDING
    assert position.holder_id in {p.pk for p in pickers}


def test_br01_four_pickers_claiming_one_position_exactly_one_wins(scenario):
    position = scenario["position"]
    pickers = scenario["pickers"]

    outcomes = _run_together(
        lambda index: services.claim_position(pickers[index], position.pk), 4
    )

    assert [status for status, _ in outcomes].count("ok") == 1, outcomes
    assert Position.objects.filter(pk=position.pk, status=PositionStatus.PENDING).count() == 1


def test_br40_concurrent_scans_never_overcount(scenario):
    """Six required, four threads each scanning a 4-pack: two fit, two are refused."""
    position = scenario["position"]
    picker = scenario["pickers"][0]
    services.claim_position(picker, position.pk)

    outcomes = _run_together(
        lambda index: services.record_scan(picker, position.pk, "4620000000029", new_uuid()), 4
    )

    accepted = [value for status, value in outcomes if status == "ok"]
    position.refresh_from_db()

    # Whatever interleaving occurred, the invariant holds absolutely.
    assert position.qty_picked <= position.qty_required
    assert position.qty_picked == 4 * len(accepted)
    assert Scan.objects.filter(position=position, voided_at__isnull=True).count() == len(accepted)

    for status, value in outcomes:
        if status == "error":
            assert isinstance(value, WmsError)
            assert value.code == "OVER_QUANTITY"


def test_br02_two_positions_claimed_at_once_by_one_picker_only_one_sticks(scenario):
    """The partial unique index refuses the second, whichever order they land in."""
    order = scenario["order"]
    picker = scenario["pickers"][0]

    second_article = Article.objects.create(
        article="151792", name="CASTROL - 05W30 - EDGE", department=Department.OILS
    )
    Barcode.objects.create(barcode="4620000000100", article=second_article, multiplier=1)
    second = Position.objects.create(
        order=order,
        article=second_article,
        line_name=second_article.name,
        department=Department.OILS,
        qty_required=2,
    )
    targets = [scenario["position"].pk, second.pk]

    outcomes = _run_together(
        lambda index: services.claim_position(picker, targets[index]), 2
    )

    assert [status for status, _ in outcomes].count("ok") == 1, outcomes
    assert Position.objects.filter(holder=picker, status=PositionStatus.PENDING).count() == 1


def test_immediate_transaction_mode_is_configured():
    """Doc 02 §3.1: without this, ordinary concurrent use produces `database is locked`."""
    assert connection.settings_dict["OPTIONS"]["transaction_mode"] == "IMMEDIATE"


def test_the_test_database_is_a_real_file_not_memory():
    """Doc 02 §10 states this outright, so it is asserted rather than assumed."""
    assert ":memory:" not in str(connection.settings_dict["NAME"])


# --------------------------------------------------------------------------
# The guarantees that live in the database, not in service code
# --------------------------------------------------------------------------
#
# Doc 02 §8 says of BR-02 and BR-40: "No service code can violate this rule."
# That is only true while the constraints actually exist in the schema, and doc
# 02 §5.6 warns that Django's schema editor rebuilds SQLite tables during many
# migrations. A constraint silently dropped by a future migration would leave
# the service code reading correctly while the guarantee was gone.


def declared_constraints():
    """Every constraint the models declare, discovered rather than listed.

    A hand-written list goes stale the moment someone adds a rule; deriving it
    from the models means a new constraint is covered automatically, and a
    constraint that disappears fails here.
    """
    from django.apps import apps as django_apps

    return {
        constraint.name: model._meta.label
        for model in django_apps.get_models()
        for constraint in model._meta.constraints
    }


def test_every_declared_constraint_reached_the_database(db):
    """Doc 02 §8 says of BR-02 and BR-40: "No service code can violate this
    rule." That is only true while the constraint exists in the schema.

    Doc 02 §5.6 warns that Django's schema editor rebuilds SQLite tables during
    many migrations, which is exactly how one disappears without anyone
    noticing — the service code still reads correctly, and the guarantee is
    simply gone.
    """
    with connection.cursor() as cursor:
        rows = cursor.execute(
            "SELECT name, sql FROM sqlite_master WHERE type IN ('index', 'table')"
        ).fetchall()
    schema = " ".join(f"{name or ''} {sql or ''}" for name, sql in rows)

    declared = declared_constraints()
    assert len(declared) >= 15, "constraints have been removed from the models"

    missing = {name: label for name, label in declared.items() if name not in schema}
    assert not missing, f"declared but absent from the database: {missing}"


def test_the_br02_index_is_partial(db):
    """A plain unique index on `holder` would be catastrophically wrong.

    It would stop a picker completing a second position ever, because the
    completed rows would collide. The rule is *one pending* position, so the
    index must carry its `WHERE status = 'pending'` condition.
    """
    with connection.cursor() as cursor:
        sql = cursor.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'uniq_one_pending_position_per_picker'"
        ).fetchone()[0]

    assert "WHERE" in sql.upper()
    assert "pending" in sql


def test_two_scans_racing_on_one_client_uuid_replay_rather_than_crash(
    db, oils_picker, oil_article, monkeypatch
):
    """The pre-check sits outside the transaction, so it can miss.

    Two requests carrying one id can both find nothing and both come through;
    the second then hits the unique index. That surfaced as an unmapped
    `IntegrityError` — a 500, which the picker's app reads as a network fault
    and retries. The designed answer is the one the first request got.

    Simulated by blinding the pre-check, which is exactly what losing the race
    looks like from the second request's point of view.
    """
    from apps.accounts.services import clock_in
    from apps.catalog.models import Barcode
    from apps.orders.models import Scan
    from apps.orders import services as order_services
    from apps.picking import services as picking
    from tests.conftest import line, onec_order

    Barcode.objects.get_or_create(
        barcode="4620000000012", defaults={"article": oil_article, "multiplier": 1}
    )
    clock_in(oils_picker)
    order = order_services.apply_order_payload(
        onec_order(doc_number="95001", lines=[line(oil_article.article, oil_article.name, 3)])
    )
    position = order.positions.get()
    picking.claim_position(oils_picker, position.pk)

    key = "44444444-4444-4444-4444-444444444444"
    first = picking.record_scan(oils_picker, position.pk, "4620000000012", key)

    original = Scan.objects.filter
    missed = []

    def blind(*args, **kwargs):
        # Only the *first* look misses, which is what losing the race means: the
        # other request had not committed yet. The re-read after the rollback is
        # the whole point of the fix and has to see the row.
        if "client_uuid" in kwargs and not missed:
            missed.append(True)
            return Scan.objects.none()
        return original(*args, **kwargs)

    monkeypatch.setattr(Scan.objects, "filter", blind)
    try:
        second = picking.record_scan(oils_picker, position.pk, "4620000000012", key)
    finally:
        monkeypatch.undo()

    assert second["qtyPicked"] == first["qtyPicked"] == 1, "the same answer, not a second count"
    position.refresh_from_db()
    assert position.qty_picked == 1
    assert Scan.objects.filter(position=position).count() == 1
