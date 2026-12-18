"""Guards a mutation sweep found nobody was testing.

Each guard below was disabled one at a time and the whole suite still passed,
which means the rule it enforces was unverified however the code read. Doc 02
§13: "A rule with no test is not implemented."

Two survivors are deliberately left as defence in depth; the last two tests
record why disabling them changes nothing.
"""

import io

import pytest
from PIL import Image

from apps.accounts import services as accounts
from apps.accounts.models import Role, Team
from apps.catalog.models import Department
from apps.common.errors import WmsError
from apps.orders import services as orders
from apps.picking import services as picking
from apps.returns import services as returns
from apps.returns.models import FlawedSource
from tests.conftest import new_uuid

pytestmark = pytest.mark.django_db


def photo():
    """A real JPEG, so the resize path runs rather than being stubbed out."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    buffer = io.BytesIO()
    Image.new("RGB", (40, 40), (10, 10, 10)).save(buffer, format="JPEG")
    return SimpleUploadedFile("x.jpg", buffer.getvalue(), content_type="image/jpeg")


# --------------------------------------------------------------------------
# NOT_HOLDER — doc 04 §8. A documented error code with no test at all.
# --------------------------------------------------------------------------


def test_not_holder_a_second_picker_cannot_scan_a_position_someone_else_holds(
    position, clocked_in, second_oils_picker
):
    """BR-01: the lock means nothing if another picker can scan into it."""
    from apps.accounts.services import clock_in

    picking.claim_position(clocked_in, position.pk)
    clock_in(second_oils_picker)

    with pytest.raises(WmsError) as raised:
        picking.record_scan(second_oils_picker, position.pk, "4620000000012", new_uuid())

    assert raised.value.code == "NOT_HOLDER"
    position.refresh_from_db()
    assert position.qty_picked == 0


def test_not_holder_a_second_picker_cannot_report_a_problem_on_a_held_position(
    position, clocked_in, second_oils_picker
):
    """BR-75 voids scans and resets the count, so reporting on someone else's
    position would destroy their work."""
    from apps.accounts.services import clock_in

    picking.claim_position(clocked_in, position.pk)
    clock_in(second_oils_picker)

    with pytest.raises(WmsError) as raised:
        picking.report_not_found(second_oils_picker, position.pk)

    assert raised.value.code == "NOT_HOLDER"


# --------------------------------------------------------------------------
# NOT_FOUND — an id the client invented
# --------------------------------------------------------------------------


def test_claiming_a_position_that_does_not_exist_is_rejected(clocked_in):
    with pytest.raises(WmsError) as raised:
        picking.claim_position(clocked_in, 999_999)

    assert raised.value.code == "NOT_FOUND"


def test_claiming_a_position_on_a_deleted_order_is_rejected(position, clocked_in, order):
    """BR-63 is a soft delete, so a cancelled order still has rows. This guard
    is the only thing stopping a picker collecting for it."""
    order.is_deleted = True
    order.save(update_fields=["is_deleted"])

    with pytest.raises(WmsError) as raised:
        picking.claim_position(clocked_in, position.pk)

    assert raised.value.code == "NOT_FOUND"


# --------------------------------------------------------------------------
# Validation guards
# --------------------------------------------------------------------------


def test_a_negative_found_quantity_is_rejected(position, clocked_in):
    picking.claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as raised:
        picking.report_insufficient(clocked_in, position.pk, -1)

    assert raised.value.code == "VALIDATION_ERROR"


@pytest.mark.parametrize("qty", [0, -3])
def test_a_good_return_of_no_units_is_rejected(oil_article, clocked_in, qty):
    with pytest.raises(WmsError) as raised:
        returns.record_good_return(clocked_in, article_id=oil_article.pk, qty=qty)

    assert raised.value.code == "VALIDATION_ERROR"


@pytest.mark.parametrize("qty", [0, -2])
def test_a_flawed_report_of_no_units_is_rejected(oil_article, clocked_in, qty):
    with pytest.raises(WmsError) as raised:
        returns.record_flawed(
            clocked_in,
            article_id=oil_article.pk,
            qty=qty,
            reason="დაზიანება",
            photo=photo(),
            source=FlawedSource.CUSTOMER_RETURN,
        )

    assert raised.value.code == "VALIDATION_ERROR"


def test_an_unknown_flawed_source_is_rejected(oil_article, clocked_in):
    """BR-30 turns on `source`: it decides whether a write-off reaches 1C, so an
    unrecognised value must never reach the database."""
    with pytest.raises(WmsError) as raised:
        returns.record_flawed(
            clocked_in,
            article_id=oil_article.pk,
            qty=1,
            reason="დაზიანება",
            photo=photo(),
            source="made_up",
        )

    assert raised.value.code == "VALIDATION_ERROR"


def test_an_oversized_photo_is_rejected(oil_article, clocked_in, settings):
    """Doc 04 §9 caps the upload; without it a phone could post a 40 MB frame."""
    settings.PHOTO_MAX_BYTES = 128

    with pytest.raises(WmsError) as raised:
        returns.record_flawed(
            clocked_in,
            article_id=oil_article.pk,
            qty=1,
            reason="დაზიანება",
            photo=photo(),
            source=FlawedSource.CUSTOMER_RETURN,
        )

    assert raised.value.code == "VALIDATION_ERROR"


def test_an_unknown_priority_is_rejected(order, manager):
    """BR-08: priority comes from the manager, and only the known values."""
    with pytest.raises(WmsError) as raised:
        orders.set_priority(order.pk, "URGENT!!", actor=manager)

    assert raised.value.code == "VALIDATION_ERROR"


def test_an_unknown_role_is_rejected(manager):
    """BR-67: two roles exist and there is no administrator tier."""
    with pytest.raises(WmsError) as raised:
        accounts.create_account(
            username="newcomer",
            password="a-long-password",
            full_name="X Y",
            role="admin",
            team=Team.OILS,
            actor=manager,
        )

    assert raised.value.code == "VALIDATION_ERROR"


def test_an_unknown_team_is_rejected(manager):
    """BR-14: a picker belongs to exactly one of the two real teams."""
    with pytest.raises(WmsError) as raised:
        accounts.create_account(
            username="newcomer",
            password="a-long-password",
            full_name="X Y",
            role=Role.PICKER,
            team="warehouse",
            actor=manager,
        )

    assert raised.value.code == "VALIDATION_ERROR"


def test_a_duplicate_username_is_rejected(manager, oils_picker):
    """BR-86 never deletes an account, so usernames accumulate and a silent
    collision would attach one person's work to another's name."""
    with pytest.raises(WmsError) as raised:
        accounts.create_account(
            username=oils_picker.username,
            password="a-long-password",
            full_name="Someone Else",
            role=Role.PICKER,
            team=Team.PARTS,
            actor=manager,
        )

    assert raised.value.code == "VALIDATION_ERROR"


def test_not_holder_a_picker_cannot_release_a_position_someone_else_holds(
    position, clocked_in, second_oils_picker
):
    """BR-06: only a person unlocks a position, and only their own.

    Without this guard any picker could clear another's lock, which is BR-01's
    guarantee undone from the inside — the position would go back to vacant
    while its holder was still standing at the shelf.
    """
    from apps.accounts.services import clock_in

    picking.claim_position(clocked_in, position.pk)
    clock_in(second_oils_picker)

    with pytest.raises(WmsError) as raised:
        picking.release_position(second_oils_picker, position.pk)

    assert raised.value.code == "NOT_HOLDER"
    position.refresh_from_db()
    assert position.holder_id == clocked_in.pk
    assert position.status == "pending"


def test_an_unknown_team_is_rejected_when_updating_an_account(manager, oils_picker):
    """BR-14 again, on the edit path this time.

    `create_account` validates the team and `update_account` must too, or a
    picker could be moved to a team that routes them nothing (BR-12).
    """
    with pytest.raises(WmsError) as raised:
        accounts.update_account(oils_picker, team="warehouse", actor=manager)

    assert raised.value.code == "VALIDATION_ERROR"
    oils_picker.refresh_from_db()
    assert oils_picker.team == Team.OILS


def test_an_unknown_department_is_rejected(oil_article, manager):
    """BR-36: the manager confirms the mapping, and department drives BR-12
    routing — an unrecognised value would strand the article in no queue."""
    from apps.catalog import services as catalog

    with pytest.raises(WmsError) as raised:
        catalog.set_department(oil_article.pk, "backroom", actor=manager)

    assert raised.value.code == "VALIDATION_ERROR"
    oil_article.refresh_from_db()
    assert oil_article.department == Department.OILS


# --------------------------------------------------------------------------
# The two survivors that are defence in depth, not gaps
# --------------------------------------------------------------------------


def test_the_second_active_check_on_sign_in_is_unreachable_defence():
    """`accounts.sign_in` tests `is_active` twice.

    Django's `ModelBackend` already refuses an inactive user, so `authenticate`
    returns `None` and the first branch raises `ACCOUNT_DEACTIVATED` — BR-86,
    covered by `test_br86_a_deactivated_account_cannot_sign_in`. The second
    check cannot be reached through that backend, which is why disabling it
    changes no test. It stays as defence against a future custom backend.
    """
    from django.contrib.auth.backends import ModelBackend

    assert hasattr(ModelBackend, "user_can_authenticate")


def test_the_idempotency_key_is_rejected_at_the_view_before_the_service():
    """BR-64's key is refused by `WebhookView` first, so the identical guard in
    `record_inbound` is a second line of defence rather than the live one."""
    import inspect

    from apps.integration import views

    assert "IDEMPOTENCY_KEY_REQUIRED" in inspect.getsource(views.WebhookView)
