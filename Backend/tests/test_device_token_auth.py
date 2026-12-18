"""The credential the picker's phone holds. BR-54, BR-85, BR-86.

The manager app signs in with Django's session cookie and nothing here touches
it. The picker app asks for a device token instead, because the app ships as a
downloadable one: wrapped in Capacitor it runs from `capacitor://localhost`, so
every API call is cross-origin and `SameSite` makes the session cookie
unreliable. Doc 06 §8 says to decide this before the sign-in screen is written
rather than after, and this is that decision under test.

**BR-54 is the rule these tests are really about.** One signed-in device per
person has to mean one device, not one of each kind — a picker whose phone still
answered after they signed in at a desk would be exactly the hole the rule
exists to close.
"""

from datetime import timedelta

import pytest
from django.contrib.sessions.models import Session
from rest_framework.test import APIClient

from apps.accounts.authentication import hash_token
from apps.accounts.models import DeviceToken
from apps.accounts.services import update_account
from apps.common.timeutils import now

pytestmark = pytest.mark.django_db


def sign_in(api, username: str, password: str, *, on_a_phone: bool = False):
    return api.post(
        "/api/auth/login",
        {"username": username, "password": password, "issueToken": on_a_phone},
        format="json",
    )


def phone(username: str, password: str) -> tuple[APIClient, str]:
    """A client that behaves the way the picker app will, and its token.

    Two things here are what make these tests worth having, and both would be
    lost by reusing the `api` fixture:

    **CSRF enforcement is left on.** DRF's test client disables it by default,
    which would let a token path that wrongly demanded a CSRF header pass every
    test here and then fail on every write from inside the native shell, where
    no such cookie exists.

    **The cookie jar is emptied.** The native build carries no cookies at all,
    so anything the sign-in response happened to set would otherwise keep the
    client working even if the token itself did nothing.
    """
    client = APIClient(SERVER_NAME="localhost", enforce_csrf_checks=True)
    response = sign_in(client, username, password, on_a_phone=True)
    assert response.status_code == 200
    token = response.json()["token"]
    assert token

    client.cookies.clear()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client, token


# --------------------------------------------------------------------------
# The credential works at all
# --------------------------------------------------------------------------


def test_a_bearer_token_authenticates_a_request(oils_picker):
    pocket, _ = phone("gio", "picker-pass-1")

    response = pocket.get("/api/me")

    assert response.status_code == 200
    assert response.json()["user"]["fullName"] == "Giorgi K."


def test_a_token_client_can_post_without_a_csrf_cookie(oils_picker):
    """The one that would have bitten silently.

    CSRF protection exists to stop another origin using the browser's cookie.
    Nothing sends a token automatically, so there is nothing to protect
    against — and demanding the header anyway would leave every write in the
    picker app failing from inside the native shell, where no CSRF cookie is
    ever set. Clocking in is the first write the app makes, so it is the one
    worth proving.
    """
    pocket, _ = phone("gio", "picker-pass-1")

    response = pocket.post("/api/shifts/clock-in")

    assert response.status_code == 200
    assert response.json()["shift"]["clockedInAt"]


def test_the_manager_app_is_unchanged_and_gets_no_token(api, manager):
    response = sign_in(api, "nino", "manager-pass-1")

    assert response.status_code == 200
    assert response.json()["token"] is None
    assert not DeviceToken.objects.filter(user=manager).exists()
    # And the session cookie still works, which is the whole manager app.
    assert api.get("/api/me").status_code == 200


def test_the_token_is_never_stored_in_plain_text(oils_picker):
    _, token = phone("gio", "picker-pass-1")

    stored = DeviceToken.objects.get(user=oils_picker)
    assert stored.key_hash != token
    assert stored.key_hash == hash_token(token)


# --------------------------------------------------------------------------
# BR-54 — one signed-in device, across both kinds of credential
# --------------------------------------------------------------------------


def test_br54_signing_in_on_a_phone_signs_out_the_desktop(api, oils_picker):
    assert sign_in(api, "gio", "picker-pass-1").status_code == 200
    oils_picker.refresh_from_db()
    desk_key = oils_picker.current_session_key
    assert Session.objects.filter(session_key=desk_key).exists()

    phone("gio", "picker-pass-1")

    oils_picker.refresh_from_db()
    assert not Session.objects.filter(session_key=desk_key).exists()
    # And nothing is left pointing at a session that no longer exists.
    assert oils_picker.current_session_key is None


def test_br54_signing_in_at_a_desk_revokes_the_phone(api, oils_picker):
    pocket, _ = phone("gio", "picker-pass-1")
    assert pocket.get("/api/me").status_code == 200

    sign_in(api, "gio", "picker-pass-1")

    # The phone in their locker stops answering, immediately.
    refused = pocket.get("/api/me")
    assert refused.status_code == 401
    assert refused.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_br54_a_second_phone_replaces_the_first(api, oils_picker):
    first, _ = phone("gio", "picker-pass-1")
    second, _ = phone("gio", "picker-pass-1")

    assert first.get("/api/me").status_code == 401
    assert second.get("/api/me").status_code == 200
    # One row per person, enforced by the database rather than by hope.
    assert DeviceToken.objects.filter(user=oils_picker).count() == 1


# --------------------------------------------------------------------------
# Refusals
# --------------------------------------------------------------------------


def test_a_token_that_was_never_issued_is_refused(api, oils_picker):
    api.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")

    response = api.get("/api/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_an_expired_token_is_refused(oils_picker):
    pocket, _ = phone("gio", "picker-pass-1")
    assert pocket.get("/api/me").status_code == 200

    DeviceToken.objects.filter(user=oils_picker).update(expires_at=now() - timedelta(seconds=1))

    assert pocket.get("/api/me").status_code == 401


# --------------------------------------------------------------------------
# BR-96 — the phone stays signed in
#
# Raised by the user: pickers were typing a password every week for no reason
# anybody could name. The term was a week because it was `SESSION_COOKIE_AGE`,
# which is a browser on a desk in an office and not a phone in an aisle.
# --------------------------------------------------------------------------


def test_br96_a_phone_is_signed_in_for_the_device_term_not_the_session_one(
    oils_picker, settings
):
    """Two numbers now, because they answer different questions."""
    phone("gio", "picker-pass-1")

    token = DeviceToken.objects.get(user=oils_picker)
    life = token.expires_at - token.issued_at

    assert life == timedelta(seconds=settings.DEVICE_TOKEN_MAX_AGE_SECONDS)
    assert life > timedelta(seconds=settings.SESSION_COOKIE_AGE)


def test_br96_using_the_app_pushes_the_expiry_back(oils_picker, settings):
    """The point of the rule. Somebody who works normally never signs in again.

    The token is aged by two days rather than waited out, which is the only way
    to test a ninety-day window in a test suite.
    """
    pocket, _ = phone("gio", "picker-pass-1")
    DeviceToken.objects.filter(user=oils_picker).update(
        expires_at=now() + timedelta(seconds=settings.DEVICE_TOKEN_MAX_AGE_SECONDS)
        - timedelta(days=2)
    )

    assert pocket.get("/api/me").status_code == 200

    token = DeviceToken.objects.get(user=oils_picker)
    remaining = token.expires_at - now()
    assert remaining > timedelta(seconds=settings.DEVICE_TOKEN_MAX_AGE_SECONDS) - timedelta(
        minutes=1
    )


def test_br96_a_busy_morning_writes_the_expiry_once(oils_picker):
    """**The reason the original design refused to slide at all.**

    `DeviceToken` carries a note about it: a write on every authenticated
    request means `/me` alone taking SQLite's single exclusive write lock away
    from eight pickers' scans, every three seconds each. Sliding is rate-limited
    to once a day, so a morning of requests writes nothing after the first.
    """
    pocket, _ = phone("gio", "picker-pass-1")
    before = DeviceToken.objects.get(user=oils_picker).expires_at

    for _ in range(10):
        assert pocket.get("/api/me").status_code == 200

    assert DeviceToken.objects.get(user=oils_picker).expires_at == before


def test_br96_a_phone_nobody_has_opened_in_months_still_expires(oils_picker, settings):
    """Sliding is not "for ever". The term runs out for a device that stopped
    being used, which is the case it should run out for."""
    pocket, _ = phone("gio", "picker-pass-1")
    DeviceToken.objects.filter(user=oils_picker).update(
        expires_at=now() - timedelta(days=1)
    )

    assert pocket.get("/api/me").status_code == 401


def test_br96_an_expired_token_is_not_revived_by_using_it(oils_picker):
    """The slide happens **after** the expiry check and only for a token that
    passed it. Ordering it the other way would make expiry unreachable: every
    request would push the deadline back before anything looked at it."""
    pocket, _ = phone("gio", "picker-pass-1")
    dead = now() - timedelta(days=1)
    DeviceToken.objects.filter(user=oils_picker).update(expires_at=dead)

    pocket.get("/api/me")

    assert DeviceToken.objects.get(user=oils_picker).expires_at == dead


def test_br96_staying_signed_in_does_not_weaken_br54(oils_picker, api):
    """A long term is only safe because everything that should end a session
    still does. Signing in elsewhere is the one that matters most — a phone left
    in a locker for ninety days must not still answer."""
    pocket, _ = phone("gio", "picker-pass-1")
    assert pocket.get("/api/me").status_code == 200

    sign_in(api, "gio", "picker-pass-1")  # at a desk, session cookie

    assert pocket.get("/api/me").status_code == 401


def test_another_authorization_scheme_is_ignored_rather_than_misread(api, oils_picker):
    """`Basic` is not ours. Reading its payload as a token would be a quiet way
    of accepting a credential meant for something else entirely."""
    api.credentials(HTTP_AUTHORIZATION="Basic Z2lvOnBpY2tlci1wYXNzLTE=")

    assert api.get("/api/me").status_code == 401


def test_signing_out_revokes_the_token(oils_picker):
    pocket, _ = phone("gio", "picker-pass-1")

    assert pocket.post("/api/auth/logout").status_code == 204

    assert not DeviceToken.objects.filter(user=oils_picker).exists()
    assert pocket.get("/api/me").status_code == 401


def test_br86_deactivating_an_account_revokes_the_phone(oils_picker, manager):
    pocket, _ = phone("gio", "picker-pass-1")
    assert pocket.get("/api/me").status_code == 200

    update_account(oils_picker, is_active=False, actor=manager)

    # The phone in their pocket stops working on its next request — within one
    # three-second poll, which is what the app already does.
    assert pocket.get("/api/me").status_code == 401
    assert not DeviceToken.objects.filter(user=oils_picker).exists()


# --------------------------------------------------------------------------
# BR-85 — changing the password on a phone
# --------------------------------------------------------------------------


def test_br85_changing_the_password_does_not_sign_the_phone_out(oils_picker):
    """The mirror of a bug this codebase already had on the desktop, where
    changing a password bounced the person to the sign-in screen and read as
    the change having failed."""
    pocket, _ = phone("gio", "picker-pass-1")

    response = pocket.post(
        "/api/auth/password",
        {"currentPassword": "picker-pass-1", "newPassword": "brand-new-pass-9"},
        format="json",
    )

    assert response.status_code == 204
    assert pocket.get("/api/me").status_code == 200


def test_br85_changing_the_password_on_a_phone_creates_no_session(oils_picker):
    """One person, one live credential.

    `update_session_auth_hash` cycles the session key, which on a token request
    would conjure a session into existence and hand the phone a second way in
    that nothing signs out.
    """
    pocket, _ = phone("gio", "picker-pass-1")

    pocket.post(
        "/api/auth/password",
        {"currentPassword": "picker-pass-1", "newPassword": "brand-new-pass-9"},
        format="json",
    )

    oils_picker.refresh_from_db()
    assert oils_picker.current_session_key is None
    assert Session.objects.count() == 0
