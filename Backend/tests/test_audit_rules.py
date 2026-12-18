"""Audit and money rules. BR-31, BR-32, doc 02 §5.1, §5.6."""

from decimal import Decimal

import pytest

from apps.common import audit
from apps.common.models import AuditLog
from apps.common.money import to_amount, to_cents, vat_of
from tests.conftest import new_uuid

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------
# BR-31 — the audit trail
# --------------------------------------------------------------------------


def test_br31_the_audit_log_is_append_only(oils_picker):
    entry = audit.record("position", 1, "claimed", actor=oils_picker)

    with pytest.raises(RuntimeError):
        entry.action = "tampered"
        entry.save()

    with pytest.raises(RuntimeError):
        entry.delete()


def test_br31_every_status_change_records_who_and_when(position, clocked_in):
    from apps.picking.services import claim_position, record_scan

    claim_position(clocked_in, position.pk)
    record_scan(clocked_in, position.pk, "4620000000036", new_uuid())

    entries = AuditLog.objects.filter(entity_type="position", entity_id=str(position.pk))
    actions = set(entries.values_list("action", flat=True))

    assert {"claimed", "scanned"} <= actions
    for entry in entries:
        assert entry.actor_id == clocked_in.pk
        assert entry.at is not None


def test_br31_a_rolled_back_change_takes_its_audit_row_with_it(position, clocked_in):
    """Written inside the same transaction as the change it records."""

    from apps.common.errors import WmsError
    from apps.picking.services import claim_position, record_scan

    claim_position(clocked_in, position.pk)
    before = AuditLog.objects.count()

    with pytest.raises(WmsError):
        record_scan(clocked_in, position.pk, "0000000000000", new_uuid())

    assert AuditLog.objects.count() == before


def test_br31_the_order_lifecycle_is_recorded(order, position, clocked_in):
    from apps.picking.services import claim_position, record_scan

    claim_position(clocked_in, position.pk)
    record_scan(clocked_in, position.pk, "4620000000036", new_uuid())

    actions = set(
        AuditLog.objects.filter(entity_type="order", entity_id=str(order.pk)).values_list(
            "action", flat=True
        )
    )
    assert "completed" in actions


def test_br86_deactivating_a_user_leaves_their_audit_rows_resolvable(
    oils_picker, manager
):
    from apps.accounts.services import update_account

    audit.record("position", 1, "claimed", actor=oils_picker)
    update_account(oils_picker, is_active=False, actor=manager)

    entry = AuditLog.objects.filter(action="claimed").first()
    assert entry.actor.full_name == "Giorgi K."


# --------------------------------------------------------------------------
# BR-32 — corrections belong in 1C
# --------------------------------------------------------------------------


def test_br32_no_service_edits_or_reverses_a_completed_scan():
    """A manager cannot edit or reverse a completed scan. Corrections go to 1C."""
    from apps.picking import services

    assert not hasattr(services, "edit_scan")
    assert not hasattr(services, "reverse_scan")
    assert not hasattr(services, "delete_scan")
    # The only thing that touches a recorded scan is BR-75 voiding, which is a
    # picker reporting a problem — not a manager correcting a count.
    assert hasattr(services, "_void_scans")


# --------------------------------------------------------------------------
# Money — doc 02 §5.1
# --------------------------------------------------------------------------


def test_money_is_never_a_float():
    with pytest.raises(TypeError):
        to_amount(150.0)


def test_money_parses_the_1c_four_decimal_form():
    assert to_amount("150.0000") == Decimal("150.0000")
    assert to_amount("1740.00") == Decimal("1740.0000")
    assert to_amount(None) == Decimal("0")


def test_vat_is_contained_in_the_total_not_added_on_top():
    # The doc 01 example: სულ 350.00, მათ შორის დღგ 53.39.
    assert vat_of(Decimal("350.00")) == Decimal("53.39")
    # And never more than the amount it sits inside.
    assert vat_of(Decimal("100.00")) < Decimal("100.00")


def test_display_rounding_is_half_up():
    assert to_cents(Decimal("36.605")) == Decimal("36.61")


def test_drf_renders_decimals_as_strings(settings):
    """Doc 02 §5.1: JavaScript must never turn 240.00 into a float."""
    assert settings.REST_FRAMEWORK["COERCE_DECIMAL_TO_STRING"] is True


def test_no_model_uses_a_float_field():
    """`FloatField` is banned outright (doc 02 §3.2)."""
    from django.apps import apps
    from django.db.models import FloatField

    offenders = [
        f"{model.__name__}.{field.name}"
        for model in apps.get_models()
        for field in model._meta.get_fields()
        if isinstance(field, FloatField)
    ]
    assert offenders == []


#: The one service allowed to lock a row, and the exact form it may use.
#:
#: The rule this guards used to be absolute, and its reason was that
#: `select_for_update()` is a silent no-op on SQLite (doc 02 §3.2, §8) — code
#: that reads as though it locks while racing freely is worse than code that
#: plainly does not lock. Every concurrency rule in the system was therefore
#: settled without one: BR-01 by a conditional `UPDATE ... WHERE status =
#: 'vacant'` that counts affected rows, BR-02 by a partial unique index.
#:
#: PostgreSQL is now a supported engine (`config/settings/base.py`), and there
#: the no-op argument does not apply — while the thing SQLite gave for free does
#: not either. `transaction_mode = IMMEDIATE` took the write lock at BEGIN and
#: serialised everything; PostgreSQL runs READ COMMITTED and does not. The scan
#: path is the one place that reads a counter, compares it, and writes it back
#: (`qty_picked + multiplier`, BR-39/BR-40), so it is the one place that needs a
#: real lock.
SELECT_FOR_UPDATE_ALLOWED = {
    # `of=("self",)` and nothing wider. A bare `select_for_update()` beside the
    # `select_related` there would lock the joined `orders` and `articles` rows
    # too, and two pickers scanning different positions of one order would queue
    # behind each other for no reason.
    "apps/picking/services.py": '.select_for_update(of=("self",))',
}


def test_no_service_uses_select_for_update():
    """Doc 02 §3.2, §8, and the PostgreSQL move.

    Still a ban everywhere the argument holds. `SELECT_FOR_UPDATE_ALLOWED` names
    the single documented exception and the exact call form it is allowed to
    use, so a second one — or a widening of that one — fails here rather than
    being discovered as a deadlock under load.
    """
    from pathlib import Path

    from django.conf import settings

    # The call form only. `apps/picking/services.py` discusses it in prose as
    # well, and those mentions must stay legal.
    offenders = []
    for path in Path(settings.BASE_DIR).glob("apps/**/*.py"):
        source = path.read_text(encoding="utf-8")
        if ".select_for_update(" not in source:
            continue

        name = path.relative_to(settings.BASE_DIR).as_posix()
        permitted = SELECT_FOR_UPDATE_ALLOWED.get(name)
        # One occurrence, in the permitted form. `count` rather than `in`, or a
        # second bare call in the same file would hide behind the allowed one.
        if permitted is None or source.count(".select_for_update(") != 1:
            offenders.append(name)
        elif permitted not in source:
            offenders.append(f"{name} (not the permitted {permitted!r} form)")

    assert offenders == []
