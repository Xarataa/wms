"""The cron-driven management commands. Doc 02 §7.

Every one must be idempotent and safe to run twice, so each test runs it twice.
"""

import gzip
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.common.management.commands.export_vocabulary import _frontend_i18n_dir
from apps.common.timeutils import now
from apps.integration import services as integration
from apps.integration.models import OutboxEvent
from apps.notifications.models import Notification, NotificationType

pytestmark = pytest.mark.django_db


def run(command: str, *args, **kwargs) -> str:
    out = StringIO()
    call_command(command, *args, stdout=out, **kwargs)
    return out.getvalue()


# --------------------------------------------------------------------------
# flag_stalled_outbox — risk R-9
# --------------------------------------------------------------------------


def test_flag_stalled_outbox_is_quiet_when_the_outbox_drains(manager):
    integration.enqueue("stock_return_good", "return-good-1", {"article": "151776"})

    output = run("flag_stalled_outbox")

    assert "stalled=0 alerted=0" in output
    assert Notification.objects.filter(user=manager).count() == 0


def test_flag_stalled_outbox_alerts_managers_once(manager, settings):
    event = integration.enqueue("stock_return_good", "return-good-1", {"article": "151776"})
    OutboxEvent.objects.filter(pk=event.pk).update(
        created_at=now() - timedelta(minutes=settings.OUTBOX_ALERT_MINUTES + 5)
    )

    run("flag_stalled_outbox")
    run("flag_stalled_outbox")  # a minute later, and every minute after

    alerts = Notification.objects.filter(user=manager, type=NotificationType.OUTBOX_STALLED)
    assert alerts.count() == 1  # alerted once, not every minute


def test_a_delivered_event_never_stalls(manager, settings):
    class Accepting1C:
        def send_events(self, events):
            return [e["eventId"] for e in events]

    event = integration.enqueue("stock_return_good", "return-good-1", {"article": "151776"})
    OutboxEvent.objects.filter(pk=event.pk).update(
        created_at=now() - timedelta(minutes=settings.OUTBOX_ALERT_MINUTES + 5)
    )
    integration.deliver_pending(client=Accepting1C())

    run("flag_stalled_outbox")

    assert Notification.objects.filter(type=NotificationType.OUTBOX_STALLED).count() == 0


# --------------------------------------------------------------------------
# reconcile_orders — BR-65
# --------------------------------------------------------------------------


def test_reconcile_reports_divergence_without_repairing_it(manager, oil_article, order, tmp_path,
                                                           settings):
    """1C has closed an order the WMS still holds open."""
    settings.FAKE_ONEC_STATE_PATH = str(tmp_path / "fake.json")

    output = run("reconcile_orders")

    assert "missing_there=1" in output
    assert Notification.objects.filter(
        user=manager, type=NotificationType.RECONCILE_DIVERGENCE
    ).exists()
    # Reported, not repaired: an automatic re-pull could mask a systematic
    # delivery failure.
    order.refresh_from_db()
    assert order.is_deleted is False


def test_reconcile_names_the_divergent_orders_rather_than_only_counting_them(
    manager, oil_article, order, tmp_path, settings
):
    """The alert is the only signal that an order went missing between the two
    systems, and a count is not something a manager can act on.

    It read *"1C has 1 order the WMS does not"* with no way to say which, so
    recovering one meant a shell and somebody who already knew to go looking.
    """
    settings.FAKE_ONEC_STATE_PATH = str(tmp_path / "fake.json")

    run("reconcile_orders")

    alert = Notification.objects.get(user=manager, type=NotificationType.RECONCILE_DIVERGENCE)
    assert order.doc_number in alert.body


def test_reconcile_is_quiet_when_both_sides_agree(manager, tmp_path, settings):
    settings.FAKE_ONEC_STATE_PATH = str(tmp_path / "fake.json")

    output = run("reconcile_orders")

    assert "missing_here=0 missing_there=0" in output
    assert Notification.objects.count() == 0


# --------------------------------------------------------------------------
# purge_photos — BR-79
# --------------------------------------------------------------------------


def test_purge_photos_runs_clean_on_an_empty_register():
    assert "purged=0" in run("purge_photos")
    assert "purged=0" in run("purge_photos")


# --------------------------------------------------------------------------
# backup_database — doc 03 §11
# --------------------------------------------------------------------------


def test_backup_writes_a_verified_snapshot_and_a_catalog_export(
    transactional_db, oil_article, tmp_path
):
    """`--verify` opens the copy and reads from it: an untested backup is not one.

    `transactional_db` because SQLite refuses `VACUUM INTO` inside a
    transaction, and the usual test wrapper is one. cron runs it in autocommit.
    """
    target = tmp_path / "backups"

    output = run("backup_database", to=str(target), verify=True)

    archives = list(target.glob("wms-*.sqlite3.gz"))
    assert len(archives) == 1
    assert "backup=" in output

    # The uncompressed snapshot is removed, and on Windows that only works if
    # the verification connection was actually closed.
    assert list(target.glob("wms-*.sqlite3")) == []

    with gzip.open(archives[0], "rb") as raw:
        assert raw.read(16).startswith(b"SQLite format 3")

    # BR-46: the two hand-built data sets are exported too, so they can be
    # rebuilt even without the database.
    assert len(list(target.glob("catalog-*.xlsx"))) == 1


def test_backup_rotation_removes_only_what_aged_out(transactional_db, oil_article, tmp_path):
    """A 45-day-old archive goes; today's stays.

    The stale file is planted rather than produced by an earlier run: snapshot
    names are stamped to the second, so two runs in the same second would write
    the same name and the test would be measuring nothing.
    """
    import os

    target = tmp_path / "backups"
    target.mkdir()
    stale = target / "wms-20260101-020000.sqlite3.gz"
    stale.write_bytes(b"old")
    old = (now() - timedelta(days=45)).timestamp()
    os.utime(stale, (old, old))

    output = run("backup_database", to=str(target), keep_days=30)

    assert "rotated=1" in output
    assert not stale.exists()
    assert len(list(target.glob("wms-*.sqlite3.gz"))) == 1  # today's survives


# --------------------------------------------------------------------------
# seed — doc 03 §11
# --------------------------------------------------------------------------


def test_seed_creates_the_real_team_shape(db):
    from apps.accounts.models import Role, Team, User

    run("seed")

    assert User.objects.filter(role=Role.MANAGER).count() == 1
    assert User.objects.filter(role=Role.PICKER, team=Team.OILS).count() == 3
    assert User.objects.filter(role=Role.PICKER, team=Team.PARTS).count() == 5
    # A seeded password is a known password; it must not survive first sign-in.
    assert User.objects.filter(must_change_password=False).count() == 0


def test_seed_is_idempotent(db):
    from apps.accounts.models import User

    run("seed")
    run("seed")

    assert User.objects.count() == 9


# --------------------------------------------------------------------------
# fake_1c — doc 02 §6, the mitigation for risks R-1 and R-2
# --------------------------------------------------------------------------
#
# This command is what makes `FakeOneCClient` a demonstration rather than a
# stub: it drives orders through the **real webhook path**, so signature
# verification, idempotency, and the full-order diff are all exercised exactly
# as they will be against the real 1C. It had no test at all, which meant the
# one thing proving the system runs without 1C access was itself unproven.


@pytest.fixture
def catalog_for_fake(db):
    """The fake's product list, loaded as real articles.

    Intake creates unknown articles itself (BR-36 leaves them unreviewed), so
    this only guarantees the fixture is deterministic rather than depending on
    that side effect.
    """
    from apps.catalog.models import Article, Department
    from apps.integration.fake_onec import FAKE_PRODUCTS

    for article, name, _price, dept in FAKE_PRODUCTS:
        Article.objects.get_or_create(
            article=article,
            defaults={"name": name, "department": dept or Department.PARTS},
        )
    return Article.objects.count()


@pytest.fixture
def fake_1c_state(settings, tmp_path):
    """The fake keeps its order state outside the WMS database, like the real
    external system it stands in for. Point it at a throwaway file."""
    settings.FAKE_ONEC_STATE_PATH = str(tmp_path / "fake_1c.json")
    settings.ONEC_ADAPTER = "fake"
    return settings


def test_fake_1c_creates_an_order_through_the_real_webhook(fake_1c_state, catalog_for_fake):
    from apps.orders.models import Order

    output = run("fake_1c", "new", count=1)

    assert "created" in output
    assert Order.objects.count() == 1
    order = Order.objects.get()
    # It came through the webhook, so intake ran: BR-50 date, BR-10 grouping.
    assert order.business_date is not None
    assert order.positions.exists()


def test_fake_1c_update_rediffs_the_order(fake_1c_state, catalog_for_fake):
    from apps.orders.models import Order

    run("fake_1c", "new", count=1)
    order = Order.objects.get()
    before = {p.article_id: p.qty_required for p in order.positions.all()}

    run("fake_1c", "update", order.doc_number)

    order.refresh_from_db()
    after = {p.article_id: p.qty_required for p in order.positions.all()}
    # The update is random, so assert the mechanism rather than a value: the
    # order survived a full-order diff and still holds coherent positions.
    assert order.positions.exists()
    assert all(qty >= 1 for qty in after.values())
    assert before or after


def test_fake_1c_delete_soft_deletes(fake_1c_state, catalog_for_fake):
    """BR-63: silence never implies deletion, and deletion is never physical."""
    from apps.orders.models import Order

    run("fake_1c", "new", count=1)
    order = Order.objects.get()

    run("fake_1c", "delete", order.doc_number)

    order.refresh_from_db()
    assert order.is_deleted is True
    assert order.deleted_at is not None
    assert Order.objects.filter(pk=order.pk).exists()  # the row stays


def test_fake_1c_list_and_reset(fake_1c_state, catalog_for_fake):
    run("fake_1c", "new", count=2)
    listing = run("fake_1c", "list")
    assert listing.strip(), "list must name the orders 1C believes are open"

    run("fake_1c", "reset")
    assert not run("fake_1c", "list").strip()


def test_fake_1c_refuses_an_unknown_document_number(fake_1c_state, catalog_for_fake):
    from django.core.management.base import CommandError

    with pytest.raises(CommandError):
        run("fake_1c", "update", "does-not-exist")


# --------------------------------------------------------------------------
# seed --with-catalog — the command that makes the system worth looking at
# --------------------------------------------------------------------------


def test_seed_with_catalog_gives_every_article_scannable_barcodes(db):
    """Without barcodes nothing can be picked at all (BR-61), so a seeded
    system with an empty barcode table looks broken to anyone trying it."""
    from apps.catalog.models import Article, Barcode

    run("seed", "--with-catalog")

    assert Article.objects.exists()
    assert Barcode.objects.exists()
    # BR-36: seeded articles are pre-confirmed, so routing works immediately
    # rather than leaving everything stranded on the review list.
    assert not Article.objects.filter(department_reviewed=False).exists()
    # BR-39: mixed pack sizes, or there is nothing interesting to scan.
    assert Barcode.objects.filter(multiplier__gt=1).exists()
    for article in Article.objects.all():
        assert article.barcodes.exists(), f"{article.pk} has no barcode and cannot be picked"


def test_seed_with_catalog_is_safe_to_run_twice(db):
    """It advertises itself as idempotent, and it was not.

    Barcodes were built from Python's `hash()`, which is salted afresh for every
    process. The second run therefore invented different codes, failed to
    recognise the ones already there, and collided with the one-pack-size-per-
    article rule — crashing outright.
    """
    from apps.catalog.models import Barcode

    run("seed", "--with-catalog")
    first = dict(Barcode.objects.values_list("barcode", "article_id"))

    run("seed", "--with-catalog")  # must not raise
    second = dict(Barcode.objects.values_list("barcode", "article_id"))

    assert first == second, "a second run must change nothing at all"


def test_seeded_barcodes_are_the_same_on_every_machine(db):
    """A code written on a sticky note has to still scan tomorrow, and a code
    quoted in a bug report has to mean the same thing on someone else's laptop."""
    from apps.integration.fake_onec import fake_barcode as _seed_barcode

    assert _seed_barcode("151776", 0) == _seed_barcode("151776", 0)
    assert _seed_barcode("151776", 0) != _seed_barcode("151776", 1)
    assert _seed_barcode("151776", 0) != _seed_barcode("151780", 0)


def test_seed_can_generate_orders_to_pick(db):
    """`--orders` is what turns a seeded system into one you can actually walk
    through: real orders, routed to real teams."""
    from apps.orders.models import Order, Position

    run("seed", "--with-catalog", "--orders", "3")

    assert Order.objects.count() == 3
    assert Position.objects.exists()
    for order in Order.objects.all():
        assert order.positions.exists(), "an order with no lines cannot be picked"
        assert order.business_date is not None, "BR-50 groups by the Tbilisi day"


def test_seed_orders_are_safe_to_run_twice(db):
    """`--orders` on every container start used to mint three more each time."""
    from apps.orders.models import Order

    run("seed", "--with-catalog", "--orders", "3")
    run("seed", "--with-catalog", "--orders", "3")

    assert Order.objects.count() == 3
    assert Order.objects.filter(external_guid__startswith="fake-").count() == 3


# --------------------------------------------------------------------------
# export_vocabulary — doc 02 §5.7
# --------------------------------------------------------------------------

# One of the four sources these assert against — the app's dictionary — is in
# the frontend, and the backend is also published as a repository of its own.
# There, the command refuses to run at all rather than build half a review, so
# these have nothing to assert and skip with a reason.
#
# Not rewritten to pass without it: that would make them assert that a partial
# vocabulary export works, which is the thing doc 02 §5.7 exists to prevent. A
# skip says what is missing; a green tick would not.
needs_frontend = pytest.mark.skipif(
    not (_frontend_i18n_dir() / "ka.json").is_file(),
    reason="no frontend beside this checkout — set WMS_FRONTEND to one",
)


@needs_frontend
def test_the_vocabulary_export_reaches_every_place_georgian_lives(tmp_path):
    """Doc 02 §5.7: a Georgian speaker reviews the warehouse vocabulary.

    The review is only worth anything if the list is complete, and the words
    live in four places nobody would think to check together — the app's
    dictionary, the error catalogue, the labels on the enums, and notification
    texts written inline in service code. A list missing one of them gets the
    screens reviewed and leaves a push notification in whatever was guessed.
    """
    from openpyxl import load_workbook

    target = tmp_path / "vocabulary.xlsx"
    run("export_vocabulary", "--xlsx", str(target))
    workbook = load_workbook(target)

    everything = " ".join(
        str(cell.value)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value
    )

    # One from each source, so a whole category cannot go missing quietly.
    assert "ეს შეკვეთა მინიჭებულია: {assignedTo}." in everything, "the error catalogue"
    assert "პოზიცია გათავისუფლდა" in everything, "a notification title"
    assert "ვერ მოიძებნა" in everything, "an enum label"
    assert "თაროზე დაბრუნება" in everything, "the app's dictionary"


@needs_frontend
def test_the_vocabulary_export_leaves_out_what_is_not_vocabulary(tmp_path):
    """Product names, customers and drivers are **data**, not words to review.

    A reviewer correcting `MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ` would be
    correcting 1C. Comments are excluded for the same reason and by the same
    means — the file is parsed rather than grepped, so the many comments in this
    codebase mentioning `ზეთები` never reach the sheet.
    """
    from openpyxl import load_workbook

    target = tmp_path / "vocabulary.xlsx"
    run("export_vocabulary", "--xlsx", str(target))
    workbook = load_workbook(target)

    everything = " ".join(
        str(cell.value)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
        if cell.value
    )

    assert "ირაკლი შანიძე" not in everything, "a seeded customer is data"
    assert "ლაშა ტესტაძე" not in everything, "a seeded driver is data"


@needs_frontend
def test_the_vocabulary_export_finds_where_the_app_disagrees_with_itself(tmp_path):
    """One English word rendered two ways in Georgian, or one Georgian word
    doing duty for two English ones. Neither is visible from inside a screen,
    and both are exactly what a reviewer cannot spot by reading down a list."""
    from openpyxl import load_workbook

    target = tmp_path / "vocabulary.xlsx"
    run("export_vocabulary", "--xlsx", str(target))

    checks = load_workbook(target)["4. შესამოწმებელი"]
    rows = [
        [cell.value for cell in row]
        for row in checks.iter_rows(min_row=2)
        if row[0].value
    ]

    assert rows, "nothing flagged at all means the comparison is not running"
    # Every flag names the variants **and where each one is used**: half of them
    # are not defects, and only the key tells a reviewer which half.
    assert all("←" in str(row[2]) for row in rows)


# --------------------------------------------------------------------------
# export_error_codes — doc 05 §1, module 11
# --------------------------------------------------------------------------


def test_error_codes_export_carries_the_whole_catalog(tmp_path):
    """Doc 05 §1: every domain error code maps to a designed state.

    The frontend commits this file and a test there asserts each code has a
    designed presentation. That only protects anything if the export is
    complete, so this checks the count rather than a sample.
    """
    import json

    from apps.common.errors import ERROR_CATALOG

    target = tmp_path / "error-codes.json"
    run("export_error_codes", "--file", str(target))
    exported = json.loads(target.read_text(encoding="utf-8"))

    assert set(exported) == set(ERROR_CATALOG)
    assert len(exported) == len(ERROR_CATALOG)


def test_error_codes_export_keeps_both_languages_and_the_status(tmp_path):
    """A code carries the status it is served with, and both messages.

    The messages are reference only — the server interpolates and sends them per
    request, because only it knows the holder's name. Exporting them anyway lets
    a designer read what a state will say without opening Django.
    """
    import json

    target = tmp_path / "error-codes.json"
    run("export_error_codes", "--file", str(target))
    exported = json.loads(target.read_text(encoding="utf-8"))

    held = exported["POSITION_ALREADY_HELD"]
    assert held["status"] == 409
    assert "{holderName}" in held["message"]
    assert "{holderName}" in held["messageKa"]


def test_error_codes_export_is_byte_identical_on_a_second_run(tmp_path):
    """The file is committed, so an unstable export would put noise in every
    diff and make `pnpm types:check` cry wolf."""
    first, second = tmp_path / "a.json", tmp_path / "b.json"

    run("export_error_codes", "--file", str(first))
    run("export_error_codes", "--file", str(second))

    assert first.read_bytes() == second.read_bytes()


def test_error_codes_export_creates_the_directory_it_is_given(tmp_path):
    """A fresh checkout has no `Frontend/shared/src/types/` until this runs."""
    target = tmp_path / "does" / "not" / "exist" / "error-codes.json"

    run("export_error_codes", "--file", str(target))

    assert target.is_file()


# --------------------------------------------------------------------------
# reset_password — BR-95's last resort
#
# The screen answers every ordinary case. This is for the day both managers are
# locked out at once, when there is no screen left to fix it from.
# --------------------------------------------------------------------------


def test_reset_password_issues_one_and_forces_its_replacement(oils_picker):
    """It has to be usable and it has to be temporary — a console reset that
    left the typed password in place for ever would be worse than the lockout."""
    output = run("reset_password", "gio")

    oils_picker.refresh_from_db()
    printed = output.split()[1]
    assert oils_picker.check_password(printed)
    assert oils_picker.must_change_password is True


def test_reset_password_names_a_manager_account_as_one(manager):
    """The case it exists for. Somebody on a console at seven in the morning
    should be told they have just handed out manager access."""
    output = run("reset_password", manager.username)

    assert "manager account" in output


def test_reset_password_refuses_a_closed_account_unless_asked(oils_picker):
    """BR-86: a password would not let them in, so issuing one silently would
    leave whoever ran it believing the problem was fixed."""
    oils_picker.is_active = False
    oils_picker.save(update_fields=["is_active"])

    with pytest.raises(CommandError) as caught:
        run("reset_password", "gio")
    assert "deactivated" in str(caught.value)

    output = run("reset_password", "gio", reactivate=True)

    oils_picker.refresh_from_db()
    assert oils_picker.is_active
    assert "Reopened" in output


def test_reset_password_lists_the_accounts_when_the_name_is_wrong(oils_picker):
    """Somebody is reading a name off a phone. There is nobody on a server
    console to keep the usernames from."""
    with pytest.raises(CommandError) as caught:
        run("reset_password", "gyo")

    assert "gio" in str(caught.value)


def test_reset_password_is_recorded_as_having_no_actor(oils_picker):
    """Nobody is signed in — that is the situation. The audit row says so, which
    is what tells it apart from a manager doing it from the screen."""
    from apps.common.models import AuditLog

    run("reset_password", "gio")

    entry = AuditLog.objects.filter(entity_type="user", action="password_reset").get()
    assert entry.actor_id is None


# --------------------------------------------------------------------------
# bootstrap_admin — the first account on an empty database
#
# The closed loop it breaks: `migrate` creates tables and no rows, BR-67 allows
# no self-registration, and accounts are created by a manager from the manager
# app — which requires already being a manager. A freshly built machine
# therefore rejected every password, with nothing on screen able to say why.
# --------------------------------------------------------------------------


def test_bootstrap_admin_creates_a_manager_who_can_reach_the_admin(db):
    """Three properties, and the account is unusable without all three.

    `role=manager` because every API guard reads it and BR-67 has no third
    tier; `is_staff` because that is what opens `/admin/`; `is_superuser`
    because a staff account with no permissions sees an empty index page.
    """
    from apps.accounts.models import Role, User

    call_command("bootstrap_admin")
    user = User.objects.get(username="admin")

    assert user.role == Role.MANAGER
    assert user.team is None  # BR-14: a manager holds no team
    assert user.is_staff and user.is_superuser and user.is_active


def test_bootstrap_admin_forces_a_change_of_the_default_password(db):
    """The default is written in the source, so "who knows this password" is
    "everyone who can read the repository". `must_change_password` is what
    keeps that true for five minutes rather than for ever."""
    from apps.accounts.models import User

    call_command("bootstrap_admin")
    user = User.objects.get(username="admin")

    assert user.check_password("change-me-2026")
    assert user.must_change_password is True


def test_a_password_chosen_by_the_operator_is_not_forced_to_change(db):
    """A different bargain: nobody but them knows it, so there is nothing to
    retire at first sign-in."""
    from apps.accounts.models import User

    call_command("bootstrap_admin", "--username", "nino", "--password", "chosen-by-me-42")

    assert User.objects.get(username="nino").must_change_password is False


def test_bootstrap_admin_never_overwrites_an_existing_password(db):
    """It runs on **every** container start. Resetting the password here would
    silently undo the change the first sign-in asked for, every restart."""
    from apps.accounts.models import User

    call_command("bootstrap_admin")
    user = User.objects.get(username="admin")
    user.set_password("something-they-chose-later")
    user.must_change_password = False
    user.save()

    call_command("bootstrap_admin")
    user.refresh_from_db()

    assert user.check_password("something-they-chose-later")
    assert user.must_change_password is False


def test_bootstrap_admin_reopens_the_account_that_locked_everybody_out(db):
    """Each of these alone is a locked door, and all three are reachable by
    ordinary use — BR-86 closing the last manager, or `is_staff` cleared by
    somebody tidying up in the admin. The password is still not touched."""
    from apps.accounts.models import Role, User

    call_command("bootstrap_admin")
    User.objects.filter(username="admin").update(
        is_active=False, is_staff=False, is_superuser=False, role=Role.PICKER, team="oils"
    )

    call_command("bootstrap_admin")
    user = User.objects.get(username="admin")

    assert user.is_active and user.is_staff and user.is_superuser
    assert user.role == Role.MANAGER
    assert user.team is None


def test_bootstrap_admin_reads_the_environment_compose_sets(db, monkeypatch):
    """docker-compose.yml passes WMS_ADMIN_USERNAME and WMS_ADMIN_PASSWORD."""
    from apps.accounts.models import User

    monkeypatch.setenv("WMS_ADMIN_USERNAME", "lasha")
    monkeypatch.setenv("WMS_ADMIN_PASSWORD", "read-from-the-environment")

    call_command("bootstrap_admin")

    assert User.objects.get(username="lasha").check_password("read-from-the-environment")
