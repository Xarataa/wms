"""Account, session, and shift rules. BR-04, BR-14, BR-34, BR-51, BR-54, BR-67, BR-70, BR-85, BR-86.

Business rules live here and nowhere else (doc 02 §4).
"""

from __future__ import annotations

import logging
import secrets

from django.contrib.auth import authenticate, update_session_auth_hash
from django.contrib.auth import login as django_login
from django.contrib.auth import logout as django_logout
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from apps.accounts.authentication import issue_token, revoke_token
from apps.accounts.models import DeviceToken, Role, Shift, Team, User
from apps.common import audit
from apps.common.errors import WmsError
from apps.common.timeutils import now

# `orders.models` only — never `orders.services`, and never `picking` at all.
# The edge is one-directional and carries data, not behaviour: `orders.models`
# names `accounts.User` as a string FK and imports no Python from here, so
# nothing comes back. The same shape `orders.services` already has on
# `picking.models`, and for the same reason.
#
# Reaching `picking.services.force_release` instead — which does the identical
# thing — would close the cycle accounts -> picking -> notifications ->
# accounts, which is the cycle the whole module is arranged to avoid.
from apps.orders.models import Position, PositionStatus

logger = logging.getLogger("wms.accounts")


# --------------------------------------------------------------------------
# Sign-in — BR-54, BR-86
# --------------------------------------------------------------------------


def sign_in(
    request, username: str, password: str, issue_device_token: bool = False
) -> tuple[User, str | None]:
    """BR-54: one signed-in device per person.

    Django keys sessions by session key rather than by user, so the previous
    device is signed out explicitly: delete the session named on the user record
    before creating the new one. The old phone is logged out immediately rather
    than at its next expiry.

    **Two kinds of credential, and never both at once.** The manager app signs in
    with the session cookie; the picker app asks for a device token, because
    inside the native build every call is cross-origin and the cookie stops
    being reliable. BR-54 spans the two: whichever is asked for, the previous
    session *and* the previous token are revoked, so signing in on a phone ends
    the desktop's session and signing in at a desk ends the phone's token.
    Issuing a token therefore deliberately does **not** call `django_login` —
    one person, one live credential, and no second way in left lying around.
    """
    user = authenticate(request, username=username, password=password)
    if user is None:
        # A deactivated account authenticates as None too, so distinguish the
        # two — BR-86 wants the person told, not left guessing.
        existing = User.objects.filter(username=username).first()
        if existing is not None and not existing.is_active:
            raise WmsError("ACCOUNT_DEACTIVATED")
        raise WmsError("INVALID_CREDENTIALS")

    if not user.is_active:
        raise WmsError("ACCOUNT_DEACTIVATED")

    previous_key = user.current_session_key
    # Never the session this very request arrived on. BR-54 is about signing out
    # the *other* device; deleting the current one leaves `SessionMiddleware`
    # with no row to save at the end of the request, which Django raises as
    # `SessionInterrupted` and the browser sees as a bare 400.
    #
    # It happens whenever somebody signs in twice from the same browser without
    # signing out in between — re-submitting the form, or reaching the login
    # screen while a session is still live. `django_login` below cycles the key
    # for the current session anyway, so the old one stops working regardless
    # and BR-54 still holds.
    if previous_key and previous_key != request.session.session_key:
        Session.objects.filter(session_key=previous_key).delete()

    # Whichever credential is being issued, the other kind is revoked. Leaving a
    # live token behind while somebody signs in at a desk would mean the phone
    # in their locker still answered for them, which is the thing BR-54 exists
    # to prevent.
    had_token = DeviceToken.objects.filter(user=user).exists()
    revoke_token(user)

    token: str | None = None
    if issue_device_token:
        token = issue_token(user)
        # No `django_login`: the token is the credential. A session created here
        # would be a second way in that nothing signs out.
        user.current_session_key = None
    else:
        django_login(request, user)
        user.current_session_key = request.session.session_key
    user.save(update_fields=["current_session_key"])

    audit.record("user", user.pk, "signed_in", actor=user)
    logger.info(
        "sign_in user=%s token=%s displaced=%s",
        user.pk,
        issue_device_token,
        bool(previous_key or had_token),
    )
    return user, token


def sign_out(request) -> None:
    """Both credentials, not only the one this request arrived on.

    A picker signs out on the phone; nothing else of theirs may keep working.
    `django_logout` covers the session, and the token has to be revoked
    explicitly or the phone would go on answering with a credential the person
    believes they gave up.
    """
    user = request.user
    if user.is_authenticated:
        User.objects.filter(pk=user.pk).update(current_session_key=None)
        revoke_token(user)
        audit.record("user", user.pk, "signed_out", actor=user)
    django_logout(request)


def _check_password_strength(password: str, user: User | None = None) -> None:
    """Run the validators in `AUTH_PASSWORD_VALIDATORS`.

    Django only applies them where they are asked for: `set_password` hashes
    whatever it is given. Configuring the validators and never calling this made
    them decorative — `12345678` was accepted by both the self-service change
    (BR-85) and by account creation.
    """
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise WmsError("VALIDATION_ERROR", {"fields": {"password": list(exc.messages)}}) from exc


def change_password(user: User, current: str, new: str, request=None) -> None:
    """BR-85: password reset is self-service.

    `request` keeps the person signed in afterwards. Django derives a session
    auth hash from the password, so changing it invalidates every session
    belonging to that user — including the one making the change. Without
    `update_session_auth_hash` the person is bounced to the sign-in screen the
    moment they succeed, which reads as the change having failed.

    Optional because the service is also called directly, where there is no
    request to refresh. Session plumbing lives here rather than in the view for
    the same reason `sign_in` calls `django_login` here (doc 02 §4).
    """
    if not user.check_password(current):
        raise WmsError("WRONG_PASSWORD")
    _check_password_strength(new, user)
    user.set_password(new)
    user.must_change_password = False
    user.save(update_fields=["password", "must_change_password"])

    # Only when the request arrived on a session. A token-authenticated request
    # has an empty session, and `update_session_auth_hash` would cycle it into
    # existence — handing the phone a session cookie alongside its token, which
    # is the second credential `sign_in` was careful not to create. The token
    # itself is unaffected by a password change and stays valid, which is the
    # same courtesy `update_session_auth_hash` does for a browser: the device
    # doing the changing is not signed out by its own success.
    if request is not None and request.session.session_key:
        update_session_auth_hash(request, user)
        # `update_session_auth_hash` cycles the session key, and BR-54 stores
        # that key on the user. Leaving the old one recorded would make the next
        # sign-in try to delete a session that no longer exists.
        User.objects.filter(pk=user.pk).update(current_session_key=request.session.session_key)

    audit.record("user", user.pk, "password_changed", actor=user)


# --------------------------------------------------------------------------
# Forgotten passwords — BR-95
#
# BR-85 makes changing a password self-service, and it is the only way one
# changes. **It has no answer for somebody who cannot sign in to use it**, and
# that gap was total: no email, no phone number, no security question, and
# accounts created by a manager reading a first password aloud. A picker who
# forgot theirs on a Monday morning had no route back into the app at all.
# --------------------------------------------------------------------------

#: Unambiguous when read aloud across a warehouse floor and typed on a phone.
#: No `I`, `O`, `0` or `1` — the four characters that turn "read it back to me"
#: into three attempts. Upper case only, for the same reason: `l` and `I` are
#: the same glyph in most of the fonts a phone will use.
_TEMPORARY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def temporary_password() -> str:
    """Eight characters in two spoken groups — `K7FQ-M3XT`.

    **A manager reads this to somebody standing in front of them**, which is the
    whole design: the hyphen exists so it can be said as two halves rather than
    as eight characters nobody can hold in their head.

    Long enough for the validators (eight, and never all digits), random enough
    that guessing it is not a route in — and short-lived by construction, because
    `must_change_password` makes the account unusable until it is replaced.

    `secrets`, not `random`: this is a credential, however briefly.
    """
    body = "".join(secrets.choice(_TEMPORARY_ALPHABET) for _ in range(8))
    return f"{body[:4]}-{body[4:]}"


@transaction.atomic
def reset_password(user: User, *, actor) -> str:
    """BR-95: a manager issues a temporary password for somebody locked out.

    Returns the new password **in plain text, once**. It is never stored in a
    readable form and never sent anywhere — the caller shows it on the screen the
    manager is looking at, and after that the only copy is whatever they wrote
    down or said out loud.

    **`must_change_password` is what makes this safe enough to do.** Two people
    know this password from the moment it exists, exactly as they do for a new
    hire (`create_account`), so the account is unusable until the person replaces
    it at their next sign-in. That is the same machinery, reused rather than
    rebuilt.

    **Both credentials are revoked, and this is where it differs from BR-85's
    self-service change.** There, the device doing the changing keeps working —
    the person is holding it. Here the person doing the changing is not the one
    holding the phone: the account is being reset precisely because somebody
    cannot get in, and a device token left alive would mean a phone in a locker,
    or one that was lost, still answering as them. `change_password` keeps the
    token; this takes it.

    **A manager cannot reset their own password.** Being able to reach this
    endpoint means being signed in, and somebody signed in has BR-85's
    self-service change — which asks for the current password and so proves it is
    them. A self-reset would be a way to change a password without knowing the
    old one, from a desk somebody walked away from.

    **A closed account is refused** (`BR-86`). Nothing here would let them in, so
    issuing a password would only produce a credential that does not work and a
    manager who thinks the problem is fixed. Reactivate first.
    """
    if user.pk == getattr(actor, "pk", None):
        raise WmsError("CANNOT_RESET_SELF")
    if not user.is_active:
        raise WmsError("ACCOUNT_DEACTIVATED")

    password = temporary_password()
    user.set_password(password)
    user.must_change_password = True
    user.save(update_fields=["password", "must_change_password"])

    # The phone in their pocket and the desk they left signed in both stop
    # working now rather than whenever they happen to expire.
    revoke_token(user)
    if user.current_session_key:
        Session.objects.filter(session_key=user.current_session_key).delete()
        User.objects.filter(pk=user.pk).update(current_session_key=None)

    # **The password itself is never in the audit trail**, or the record of the
    # reset would be a readable credential sitting in a table that outlives it.
    audit.record("user", user.pk, "password_reset", actor=actor)
    logger.info("password_reset user=%s by=%s", user.pk, getattr(actor, "pk", None))
    return password


# --------------------------------------------------------------------------
# Accounts — BR-14, BR-67, BR-86
# --------------------------------------------------------------------------


@transaction.atomic
def create_account(
    *, username: str, password: str, full_name: str, role: str, team: str | None, actor
) -> User:
    """BR-67: two roles exist, picker and manager. There is no administrator tier."""
    if role not in Role.values:
        raise WmsError("VALIDATION_ERROR", {"fields": {"role": role}})
    # BR-14: a picker belongs to exactly one team; a manager to none. The check
    # constraint enforces it, but rejecting here gives a usable message.
    if role == Role.PICKER and team not in Team.values:
        raise WmsError("VALIDATION_ERROR", {"fields": {"team": team}})
    if role == Role.MANAGER:
        team = None
    if User.objects.filter(username=username).exists():
        raise WmsError("VALIDATION_ERROR", {"fields": {"username": "taken"}})

    first, _, last = full_name.partition(" ")
    # Not a numbered rule — BR-85 says only that password reset is self-service.
    # This is the security property behind it: a manager types the first
    # password and reads it out to the person standing in front of them, so two
    # people know it from the moment it exists. The flag is what would stop it
    # surviving the first sign-in. `seed` already set it; accounts created
    # through the manager screen did not, so every real hire kept a password
    # their manager knew indefinitely.
    #
    # The manager app gates on this before rendering anything else; the picker
    # app will do the same.
    user = User(
        username=username,
        first_name=first,
        last_name=last,
        role=role,
        team=team,
        must_change_password=True,
    )
    _check_password_strength(password, user)
    user.set_password(password)
    user.full_clean(exclude=["password"])  # doc 02 §3.2: SQLite does not enforce types
    user.save()
    audit.record("user", user.pk, "created", actor=actor, detail={"role": role, "team": team})
    return user


def _release_held_position(user: User, *, actor) -> Position | None:
    """BR-01, BR-02, BR-86: a deactivated picker cannot go on holding an item.

    Signing the phone out was only half the job. The position stayed `pending`
    with them as its holder, so BR-01 stopped every other picker from claiming
    it and BR-05 stopped the order from finishing — and the manager's dashboard
    lists only active pickers, so the held item **disappeared from the one
    screen anybody watches** at the same moment it became stuck. Recovering it
    needed a force-release from an order screen, by a manager who already knew
    to go looking.

    **Nothing is voided**, exactly as BR-06's force-release does not: the units
    are physically off the shelf, they stay with the order, and the next picker
    continues from where this one stopped. `release_count` is not incremented
    either — that counter answers "which items do pickers keep abandoning", and
    an account being switched off is not a picker abandoning anything.

    **Nobody is notified, and that is the difference from a force-release.** The
    person whose position this was has just had every credential revoked; there
    is no phone left to tell. What replaces the notification is the return
    value, which the manager's screen reports — because a released position may
    have units on a trolley belonging to somebody who has gone home, and that is
    worth saying out loud rather than leaving to be discovered.
    """
    position = (
        Position.objects.select_related("order")
        .filter(holder=user, status=PositionStatus.PENDING)
        .first()
    )
    if position is None:
        return None

    position.status = PositionStatus.VACANT
    position.holder = None
    position.claimed_at = None
    position.save(update_fields=["status", "holder", "claimed_at"])
    audit.record(
        "position",
        position.pk,
        "released_on_deactivation",
        actor=actor,
        detail={"previousHolder": user.pk, "qtyPicked": position.qty_picked},
    )
    logger.info(
        "position_released_on_deactivation position=%s user=%s qty_picked=%s",
        position.pk,
        user.pk,
        position.qty_picked,
    )
    return position


def _another_manager_exists(excluding: User) -> bool:
    """Is there a manager other than this one who could still sign in?

    Active only. A closed manager account cannot administer anything, so
    counting it would let the last usable one be closed behind it.

    No `transaction.atomic` here, and it carried one. This reads a single row,
    and doc 02 §3.1 opens every transaction in IMMEDIATE mode — so the decorator
    took SQLite's exclusive write lock to answer a question that writes nothing,
    on a path a manager hits whenever they edit an account.
    """
    return (
        User.objects.filter(role=Role.MANAGER, is_active=True).exclude(pk=excluding.pk).exists()
    )


def update_account(user: User, *, full_name=None, team=None, is_active=None, actor) -> User:
    """BR-86: accounts are deactivated, never deleted.

    Deactivating signs the person out at once — the audit trail can still
    resolve their name, but the phone in their pocket stops working — and hands
    back whatever they were holding, so the work does not freeze behind an
    account nobody can sign into. See `_release_held_position`.

    The released position is attached to the returned user as
    `released_position`, for the one caller that has to report it.
    """
    changed = []
    if full_name is not None:
        first, _, last = full_name.partition(" ")
        user.first_name, user.last_name = first, last
        changed += ["first_name", "last_name"]
    if team is not None and user.is_picker:
        if team not in Team.values:
            raise WmsError("VALIDATION_ERROR", {"fields": {"team": team}})
        user.team = team
        changed.append("team")
    released = None
    if is_active is not None:
        # Two ways this call takes the warehouse's manager off the board, and
        # neither was guarded. Both are checked before anything is written,
        # because the first thing deactivation does is revoke the token — a
        # manager who signed themselves out and *then* hit a refusal would be
        # locked out by the failure path.
        if not bool(is_active):
            # **A manager could deactivate themselves.** One click, and the
            # session it was clicked from is dead on its next request: the token
            # is revoked and the session row deleted, three lines below. There
            # is no undo, because undoing it is a manager action.
            if user.pk == getattr(actor, "pk", None):
                raise WmsError("CANNOT_DEACTIVATE_SELF")
            # And the same outcome by a longer route: deactivating the last
            # manager standing leaves an app nobody can administer. BR-86 says
            # accounts are closed and never deleted, which makes this
            # recoverable only from a shell.
            if user.is_manager and not _another_manager_exists(user):
                raise WmsError("LAST_MANAGER")

        user.is_active = bool(is_active)
        changed.append("is_active")
        if not user.is_active:
            # The phone in their pocket stops working on its next request,
            # whichever credential it holds.
            revoke_token(user)
            if user.current_session_key:
                Session.objects.filter(session_key=user.current_session_key).delete()
                user.current_session_key = None
                changed.append("current_session_key")
            # And the work they were holding goes back in the queue, or it
            # freezes behind an account nobody can sign into.
            released = _release_held_position(user, actor=actor)

    if changed:
        user.save(update_fields=changed)
        audit.record("user", user.pk, "updated", actor=actor, detail={"fields": changed})

    # Carried on the instance rather than changing the return type, which four
    # callers share and only one has any use for.
    user.released_position = released
    return user


# --------------------------------------------------------------------------
# Shifts — BR-04, BR-70
# --------------------------------------------------------------------------


@transaction.atomic
def clock_in(user: User) -> Shift:
    """BR-70: clocking in gates everything. A picker sees no orders until then."""
    if user.open_shift is not None:
        raise WmsError("ALREADY_CLOCKED_IN")
    shift = Shift.objects.create(user=user, clocked_in_at=now())
    audit.record("shift", shift.pk, "clocked_in", actor=user)
    return shift


@transaction.atomic
def clock_out(user: User) -> Shift:
    """BR-04: a picker cannot clock out while holding a pending position."""
    shift = user.open_shift
    if shift is None:
        raise WmsError("NOT_ON_SHIFT")

    held = user.held_position
    if held is not None:
        # The held position rides along in `details` so the UI can offer to jump
        # straight to it rather than making the picker hunt for it. The shape
        # comes from the model, so `accounts` stays free of `picking` — see
        # `Position.summary()`.
        raise WmsError("HOLDING_POSITION", {"heldPosition": held.summary()})

    shift.clocked_out_at = now()
    shift.save(update_fields=["clocked_out_at"])
    audit.record("shift", shift.pk, "clocked_out", actor=user)
    return shift
