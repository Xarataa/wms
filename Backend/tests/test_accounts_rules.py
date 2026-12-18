"""Account, session, and shift rules. Doc 02 §10."""

import pytest
from django.contrib.sessions.middleware import SessionMiddleware
from django.contrib.sessions.models import Session
from django.db.utils import IntegrityError
from django.test import RequestFactory

from apps.accounts import services
from apps.accounts.models import DeviceToken, Role, Team, User
from apps.common.errors import WmsError
from apps.common.models import AuditLog
from apps.picking import services as picking_services
from tests.conftest import new_uuid

pytestmark = pytest.mark.django_db


def _request():
    """A request with a real session, which `sign_in` needs to rotate."""
    request = RequestFactory().post("/api/auth/login")
    middleware = SessionMiddleware(lambda r: None)
    middleware.process_request(request)
    request.session.save()
    return request


# --------------------------------------------------------------------------
# Accounts
# --------------------------------------------------------------------------


def test_br67_only_two_roles_exist():
    assert set(Role.values) == {"picker", "manager"}
    assert "admin" not in Role.values


def test_br14_a_picker_belongs_to_exactly_one_team(manager):
    with pytest.raises(WmsError) as caught:
        services.create_account(
            username="new", password="password-1", full_name="No Team",
            role=Role.PICKER, team=None, actor=manager,
        )
    assert caught.value.code == "VALIDATION_ERROR"


def test_br14_a_manager_has_no_team(manager):
    created = services.create_account(
        username="second-manager", password="password-1", full_name="Second Manager",
        role=Role.MANAGER, team=Team.OILS, actor=manager,
    )
    assert created.team is None


def test_br14_a_manager_moves_a_picker_between_teams(manager, oils_picker):
    """Doc 05 §3.7 promises it, the API always supported it, and the screen gave
    a manager nowhere to do it — a plain label where the control should be."""
    moved = services.update_account(oils_picker, team=Team.PARTS, actor=manager)

    assert moved.team == Team.PARTS
    oils_picker.refresh_from_db()
    assert oils_picker.team == Team.PARTS


def test_br14_a_manager_is_never_given_a_team(manager):
    """The control is not offered for a manager, and the service refuses one
    anyway — BR-14 gives them none, and the check constraint would refuse it."""
    unchanged = services.update_account(manager, team=Team.OILS, actor=manager)

    assert unchanged.team is None


def test_br14_moving_a_picker_leaves_the_position_in_their_hands(
    manager, clocked_in, order
):
    """Deliberately not blocked mid-pick.

    A held position stays theirs and can still be scanned to completion — only
    the holder is checked — while the next claim reads the new team. Refusing
    until they were empty-handed would make a manager wait on a picker to solve
    a rota problem.
    """
    from apps.orders.models import Position, PositionStatus
    from apps.picking.services import claim_position

    position = Position.objects.filter(status=PositionStatus.VACANT).first()
    claim_position(clocked_in, position.pk)

    services.update_account(clocked_in, team=Team.PARTS, actor=manager)

    position.refresh_from_db()
    assert position.holder_id == clocked_in.pk, "the work is still theirs to finish"


def test_br14_an_unknown_team_is_refused(manager, oils_picker):
    with pytest.raises(WmsError) as caught:
        services.update_account(oils_picker, team="tyres", actor=manager)

    assert caught.value.code == "VALIDATION_ERROR"


def test_br14_check_constraint_refuses_a_teamless_picker(db):
    user = User(username="broken", role=Role.PICKER, team=None)
    user.set_password("password-1")
    with pytest.raises(IntegrityError):
        user.save()


def test_br86_accounts_are_deactivated_never_deleted(manager, oils_picker):
    services.update_account(oils_picker, is_active=False, actor=manager)

    oils_picker.refresh_from_db()
    assert oils_picker.is_active is False
    # The row survives, so the audit trail can still resolve the name.
    assert User.objects.filter(pk=oils_picker.pk).exists()


def test_br86_a_manager_cannot_deactivate_their_own_account(manager):
    """The one that can take the warehouse's manager account off the board.

    `update_account` never compared `user` to `actor`, so the deactivate button
    on `/people` worked on the row belonging to the person pressing it — and
    deactivation revokes the token and deletes the session, so the click that
    did it was also the last request that account could make.
    """
    with pytest.raises(WmsError) as raised:
        services.update_account(manager, is_active=False, actor=manager)

    assert raised.value.code == "CANNOT_DEACTIVATE_SELF"
    manager.refresh_from_db()
    assert manager.is_active is True


def test_br86_the_last_manager_standing_cannot_be_deactivated(manager, second_manager):
    """The same outcome by a longer route: two managers closing each other.

    Nothing stops the first, and it should not — that is an ordinary staff
    change. The second leaves an application nobody can administer, and BR-86
    means the way back is a shell rather than a screen.
    """
    services.update_account(second_manager, is_active=False, actor=manager)

    # `manager` is now the only active one, so somebody else closing them is
    # the end of the line. Deactivating requires an actor who is not the
    # target, which the guard above already covers.
    with pytest.raises(WmsError) as raised:
        services.update_account(manager, is_active=False, actor=second_manager)

    assert raised.value.code == "LAST_MANAGER"
    manager.refresh_from_db()
    assert manager.is_active is True


def test_br86_a_manager_can_still_be_deactivated_while_another_remains(
    manager, second_manager
):
    """The guard is about the *last* one, not about managers in general."""
    services.update_account(second_manager, is_active=False, actor=manager)

    second_manager.refresh_from_db()
    assert second_manager.is_active is False


def test_br86_a_closed_manager_does_not_count_as_cover(manager, second_manager):
    """A deactivated manager cannot administer anything, so it is not a spare.

    Counting the row rather than an account somebody can sign into is how the
    last usable manager gets closed behind a colleague who left in March.
    """
    services.update_account(second_manager, is_active=False, actor=manager)

    with pytest.raises(WmsError) as raised:
        services.update_account(manager, is_active=False, actor=second_manager)

    assert raised.value.code == "LAST_MANAGER"


def test_br86_deactivating_signs_the_person_out_immediately(manager, oils_picker):
    request = _request()
    services.sign_in(request, "gio", "picker-pass-1")
    oils_picker.refresh_from_db()
    assert Session.objects.filter(session_key=oils_picker.current_session_key).exists()

    services.update_account(oils_picker, is_active=False, actor=manager)

    oils_picker.refresh_from_db()
    assert oils_picker.current_session_key is None


def test_br86_deactivating_hands_back_the_item_they_were_holding(
    manager, oils_picker, clocked_in, position, second_oils_picker
):
    """Signing the phone out was only half the job.

    The position stayed `pending` with the deactivated picker as its holder, so
    BR-01 stopped anybody else claiming it and BR-05 stopped the order
    finishing — while the manager's dashboard, which lists only active pickers,
    dropped them from the one screen that would have shown it. Stuck and
    invisible at the same moment.
    """
    picking_services.claim_position(oils_picker, position.pk)

    services.update_account(oils_picker, is_active=False, actor=manager)

    position.refresh_from_db()
    assert position.status == "vacant"
    assert position.holder_id is None
    assert position.claimed_at is None

    # And it is genuinely back in the pool, not merely relabelled.
    services.clock_in(second_oils_picker)
    taken = picking_services.claim_position(second_oils_picker, position.pk)
    assert taken.holder_id == second_oils_picker.pk


def test_br86_the_released_item_is_reported_to_the_manager(
    manager, oils_picker, clocked_in, position
):
    """Those units may be on a trolley belonging to somebody who just left.

    A force-release tells the picker; there is nobody to tell here, so the
    manager is told instead rather than being left to notice a row reappear.
    """
    picking_services.claim_position(oils_picker, position.pk)

    updated = services.update_account(oils_picker, is_active=False, actor=manager)

    assert updated.released_position is not None
    assert updated.released_position.pk == position.pk


def test_br86_deactivating_a_picker_who_holds_nothing_reports_nothing(
    manager, oils_picker, clocked_in
):
    updated = services.update_account(oils_picker, is_active=False, actor=manager)

    assert updated.released_position is None


def test_br86_a_released_item_keeps_its_count_like_a_force_release(
    manager, oils_picker, clocked_in, position, oil_article
):
    """BR-06's rule, not a new one: the units are off the shelf and stay with
    the order, so the next picker continues from where this one stopped."""
    from apps.catalog.models import Barcode

    Barcode.objects.get_or_create(
        barcode="4620000000012", defaults={"article": oil_article, "multiplier": 1}
    )
    picking_services.claim_position(oils_picker, position.pk)
    picking_services.record_scan(oils_picker, position.pk, "4620000000012", new_uuid())

    services.update_account(oils_picker, is_active=False, actor=manager)

    position.refresh_from_db()
    assert position.qty_picked == 1, "nothing is voided"
    assert position.scans.filter(voided_at__isnull=True).count() == 1
    # Not abandonment — the same reason a force-release does not count either.
    assert position.release_count == 0


def test_br86_a_deactivated_account_cannot_sign_in(manager, oils_picker):
    services.update_account(oils_picker, is_active=False, actor=manager)

    with pytest.raises(WmsError) as caught:
        services.sign_in(_request(), "gio", "picker-pass-1")

    assert caught.value.code == "ACCOUNT_DEACTIVATED"


# --------------------------------------------------------------------------
# Sessions
# --------------------------------------------------------------------------


def test_br54_signing_in_signs_the_previous_device_out(oils_picker):
    first = _request()
    services.sign_in(first, "gio", "picker-pass-1")
    oils_picker.refresh_from_db()
    first_key = oils_picker.current_session_key

    second = _request()
    services.sign_in(second, "gio", "picker-pass-1")
    oils_picker.refresh_from_db()

    assert oils_picker.current_session_key != first_key
    # The old phone is logged out now, not at its next expiry.
    assert not Session.objects.filter(session_key=first_key).exists()


def test_wrong_password_is_rejected(oils_picker):
    with pytest.raises(WmsError) as caught:
        services.sign_in(_request(), "gio", "not-the-password")
    assert caught.value.code == "INVALID_CREDENTIALS"


def test_br85_password_change_is_self_service(oils_picker):
    services.change_password(oils_picker, "picker-pass-1", "brand-new-pass-9")

    oils_picker.refresh_from_db()
    assert oils_picker.check_password("brand-new-pass-9")
    assert oils_picker.must_change_password is False


def test_br85_password_change_needs_the_current_password(oils_picker):
    with pytest.raises(WmsError) as caught:
        services.change_password(oils_picker, "wrong", "brand-new-pass-9")
    assert caught.value.code == "WRONG_PASSWORD"


# --------------------------------------------------------------------------
# BR-95 — somebody forgot theirs, and BR-85 has no answer for that
#
# No email, no phone number, no security question. A picker who forgets their
# password on a Monday morning had no route back into the app at all.
# --------------------------------------------------------------------------


def test_br95_a_manager_issues_a_temporary_password(manager, oils_picker):
    """The password comes back once, in plain text, for the manager to read out.

    Nothing stores it in a readable form and no endpoint reads it back — losing
    it means resetting again, which is cheap.
    """
    password = services.reset_password(oils_picker, actor=manager)

    oils_picker.refresh_from_db()
    assert oils_picker.check_password(password)
    assert not oils_picker.check_password("picker-pass-1")


def test_br95_the_temporary_password_must_be_replaced_at_the_next_sign_in(
    manager, oils_picker
):
    """Two people know it from the moment it exists, exactly as for a new hire.
    The flag is what stops it staying that way."""
    services.reset_password(oils_picker, actor=manager)

    oils_picker.refresh_from_db()
    assert oils_picker.must_change_password is True


def test_br95_the_reset_password_actually_signs_them_in(manager, oils_picker):
    """The validators run on every password this system sets, and a temporary
    one that they refuse would be a reset nobody can use."""
    password = services.reset_password(oils_picker, actor=manager)

    user, _ = services.sign_in(_request(), "gio", password)

    assert user == oils_picker
    assert user.must_change_password is True


def test_br95_both_credentials_are_revoked(manager, oils_picker):
    """**Where this differs from BR-85's self-service change.** There the device
    doing the changing keeps working, because the person is holding it. Here
    they are not — the account is being reset precisely because somebody cannot
    get in, and a live token would leave a lost phone answering as them."""
    services.sign_in(_request(), "gio", "picker-pass-1", issue_device_token=True)
    assert DeviceToken.objects.filter(user=oils_picker).exists()

    services.reset_password(oils_picker, actor=manager)

    assert not DeviceToken.objects.filter(user=oils_picker).exists()


def test_br95_a_manager_cannot_reset_their_own_password(manager):
    """Reaching this means being signed in, and a signed-in person has BR-85 —
    which asks for the current password and so proves it is them. A self-reset
    is a way to change a password without knowing the old one, from a desk
    somebody walked away from."""
    with pytest.raises(WmsError) as caught:
        services.reset_password(manager, actor=manager)

    assert caught.value.code == "CANNOT_RESET_SELF"


def test_br95_a_manager_can_reset_the_other_manager(manager, second_manager):
    """The whole point. The client has two managers and no other way back in."""
    password = services.reset_password(second_manager, actor=manager)

    second_manager.refresh_from_db()
    assert second_manager.check_password(password)


def test_br95_a_closed_account_is_refused(manager, oils_picker):
    """BR-86. Nothing here would let them in, so issuing a password produces a
    credential that does not work and a manager who thinks it is fixed."""
    oils_picker.is_active = False
    oils_picker.save(update_fields=["is_active"])

    with pytest.raises(WmsError) as caught:
        services.reset_password(oils_picker, actor=manager)

    assert caught.value.code == "ACCOUNT_DEACTIVATED"


def test_br95_the_password_is_never_written_to_the_audit_trail(manager, oils_picker):
    """Or the record of the reset would be a readable credential sitting in a
    table that outlives it."""
    password = services.reset_password(oils_picker, actor=manager)

    entry = AuditLog.objects.filter(entity_type="user", action="password_reset").get()
    assert entry.actor_id == manager.pk
    assert password not in str(entry.detail)


def test_br95_temporary_passwords_avoid_characters_nobody_can_read_aloud(manager):
    """`I`, `O`, `0` and `1` turn "read it back to me" into three attempts, and
    a manager is saying this across a warehouse floor."""
    seen = {services.temporary_password() for _ in range(200)}

    assert all(character not in "IO01" for password in seen for character in password)
    # Two spoken groups of four, so it can be said as halves.
    assert all(len(password) == 9 and password[4] == "-" for password in seen)
    # And they are actually random — a constant would pass everything above.
    assert len(seen) > 190


# --------------------------------------------------------------------------
# Shifts
# --------------------------------------------------------------------------


def test_br70_an_open_shift_row_is_the_clocked_in_state(oils_picker):
    assert oils_picker.open_shift is None
    services.clock_in(oils_picker)
    assert oils_picker.open_shift is not None


def test_clocking_in_twice_is_refused(oils_picker):
    services.clock_in(oils_picker)
    with pytest.raises(WmsError) as caught:
        services.clock_in(oils_picker)
    assert caught.value.code == "ALREADY_CLOCKED_IN"


def test_br04_cannot_clock_out_while_holding_a_position(position, clocked_in):
    from apps.picking.services import claim_position

    claim_position(clocked_in, position.pk)

    with pytest.raises(WmsError) as caught:
        services.clock_out(clocked_in)

    assert caught.value.code == "HOLDING_POSITION"
    # The held position rides along so the UI can offer to jump straight to it.
    assert caught.value.details["heldPosition"]["positionId"] == position.pk


def test_br04_clock_out_succeeds_once_the_position_is_released(position, clocked_in):
    from apps.picking.services import claim_position, release_position

    claim_position(clocked_in, position.pk)
    release_position(clocked_in, position.pk)

    shift = services.clock_out(clocked_in)
    assert shift.clocked_out_at is not None


def test_one_open_shift_per_user_is_enforced_by_the_database(oils_picker):
    from apps.accounts.models import Shift
    from apps.common.timeutils import now

    services.clock_in(oils_picker)
    with pytest.raises(IntegrityError):
        Shift.objects.create(user=oils_picker, clocked_in_at=now())


# --------------------------------------------------------------------------
# KPI
# --------------------------------------------------------------------------


def test_br51_kpi_counts_positions_not_units(position, clocked_in):
    """A 12-unit position scores 1."""
    from apps.picking.services import claim_position, record_scan

    claim_position(clocked_in, position.pk)
    for _ in range(12):
        record_scan(clocked_in, position.pk, "4620000000012", new_uuid())

    stats = picking_services.picker_stats(clocked_in)
    assert stats["today"] == 1
    assert stats["week"] == 1
    assert stats["month"] == 1


def test_br51_an_incomplete_position_scores_nothing(position, clocked_in):
    from apps.picking.services import claim_position, record_scan

    claim_position(clocked_in, position.pk)
    record_scan(clocked_in, position.pk, "4620000000029", new_uuid())  # 4 of 12

    assert picking_services.picker_stats(clocked_in)["today"] == 0


def test_br51_a_later_1c_edit_does_not_take_back_a_finished_position(
    order, position, clocked_in, oil_article
):
    """A picker's count must not move under them months afterwards.

    Every KPI query used to identify the completing scan as the one where
    `qty_after == position.qty_required` — a number frozen on the scan against
    one 1C can still move. Reduce a line on a finished order and the scan stops
    matching, so the picker silently loses a position they did finish: on their
    profile, on the manager's dashboard, and in a month already closed.
    """
    from apps.orders.services import apply_order_payload
    from apps.picking.services import claim_position, record_scan
    from tests.conftest import line, onec_order

    claim_position(clocked_in, position.pk)
    for _ in range(12):
        record_scan(clocked_in, position.pk, "4620000000012", new_uuid())
    assert picking_services.picker_stats(clocked_in)["today"] == 1

    # 1C reduces the line on an order that was already collected.
    apply_order_payload(
        onec_order(
            doc_number=order.doc_number,
            lines=[line(oil_article.article, oil_article.name, 8)],
        )
    )

    assert picking_services.picker_stats(clocked_in)["today"] == 1, (
        "the work happened; a later edit in 1C cannot unhappen it"
    )
    assert picking_services.monthly_activity(clocked_in, 1)[0]["completed"] == 1


def test_br51_a_reopened_position_credits_both_pickers_who_finished_it(
    order, position, clocked_in, second_oils_picker, oil_article
):
    """BR-05 completion reverses, so a position really can be finished twice.

    Each picker keeps the one they finished. Deriving the completing scan from
    the live required quantity gave the second picker credit and quietly took it
    from the first.
    """
    from apps.accounts.services import clock_in
    from apps.orders.services import apply_order_payload
    from apps.picking.services import claim_position, record_scan
    from tests.conftest import line, onec_order

    claim_position(clocked_in, position.pk)
    for _ in range(12):
        record_scan(clocked_in, position.pk, "4620000000012", new_uuid())

    # 1C asks for more, and a colleague finishes the rest.
    apply_order_payload(
        onec_order(
            doc_number=order.doc_number,
            lines=[line(oil_article.article, oil_article.name, 13)],
        )
    )
    clock_in(second_oils_picker)
    position.refresh_from_db()
    claim_position(second_oils_picker, position.pk)
    record_scan(second_oils_picker, position.pk, "4620000000012", new_uuid())

    assert picking_services.picker_stats(clocked_in)["today"] == 1
    assert picking_services.picker_stats(second_oils_picker)["today"] == 1


def test_br34_a_picker_sees_only_their_own_kpi(position, clocked_in, second_oils_picker):
    from apps.picking.services import claim_position, record_scan

    claim_position(clocked_in, position.pk)
    record_scan(clocked_in, position.pk, "4620000000036", new_uuid())

    assert picking_services.picker_stats(clocked_in)["today"] == 1
    assert picking_services.picker_stats(second_oils_picker)["today"] == 0


def test_a_newly_hired_account_must_change_its_password(manager):
    """Not a numbered rule — BR-85 says only that password reset is
    self-service. This is a security property `seed` already had and hiring
    did not.

    A manager types the first password and reads it out to the person standing
    in front of them, so it is known to two people from the moment it exists.
    Without this flag it stays that way for as long as the account does — and
    the manager screen tells the manager it will be changed on first sign-in,
    which was untrue for every account created through it.
    """
    hired = services.create_account(
        username="tamar",
        password="saqartvelo-2026-ok",
        full_name="თამარ ბერიძე",
        role=Role.PICKER,
        team=Team.OILS,
        actor=manager,
    )

    assert hired.must_change_password is True


def test_changing_the_password_clears_the_must_change_flag(manager):
    """Otherwise the app would ask again on every sign-in, forever."""
    hired = services.create_account(
        username="tamar2",
        password="saqartvelo-2026-ok",
        full_name="თამარ ბერიძე",
        role=Role.PICKER,
        team=Team.OILS,
        actor=manager,
    )

    services.change_password(hired, "saqartvelo-2026-ok", "kutaisi-2026-fine")
    hired.refresh_from_db()

    assert hired.must_change_password is False


def test_br85_changing_your_password_does_not_sign_you_out(api, oils_picker):
    """The change has to leave the person where they were.

    Django derives a session auth hash from the password, so saving a new one
    invalidates every session for that user — including the one making the
    change. Without `update_session_auth_hash` the person lands back on the
    sign-in screen the instant they succeed, which reads as the change having
    failed and sends them round the loop again.

    Found by changing a password in the browser.
    """
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    changed = api.post(
        "/api/auth/password",
        {"currentPassword": "picker-pass-1", "newPassword": "brand-new-pass-9"},
        format="json",
    )
    assert changed.status_code == 204

    # Still signed in, with no second sign-in in between.
    assert api.get("/api/me").status_code == 200


def test_br54_the_stored_session_key_follows_a_password_change(api, oils_picker):
    """`update_session_auth_hash` cycles the session key, and BR-54 keeps that
    key on the user record. Leaving the stale one there would make the next
    sign-in try to delete a session that no longer exists."""
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    api.post(
        "/api/auth/password",
        {"currentPassword": "picker-pass-1", "newPassword": "brand-new-pass-9"},
        format="json",
    )
    oils_picker.refresh_from_db()

    assert Session.objects.filter(session_key=oils_picker.current_session_key).exists()
