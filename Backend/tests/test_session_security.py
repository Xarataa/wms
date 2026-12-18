"""Session handling as a browser actually experiences it. Doc 02 §3, §5.5.

The settings for these are asserted elsewhere; this asserts the behaviour. The
sign-in throttle was configured correctly-looking and did nothing at all, so a
setting being present is not evidence that the protection works.
"""

import pytest
from django.contrib.sessions.models import Session
from rest_framework.test import APIClient

from apps.accounts.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture
def strict():
    """A client that enforces CSRF the way a real browser request does.

    DRF's test client disables the check by default, which is why every other
    test can post freely — and why nothing here was covered.
    """
    return APIClient(enforce_csrf_checks=True)


def sign_in(client, username="gio", password="picker-pass-1"):
    return client.post(
        "/api/auth/login", {"username": username, "password": password}, format="json"
    )


# --------------------------------------------------------------------------
# CSRF
# --------------------------------------------------------------------------


def test_signing_in_needs_no_csrf_token(strict, oils_picker):
    """There is nothing to protect yet, and demanding one would make sign-in
    impossible for a client that has never held a cookie."""
    assert sign_in(strict).status_code == 200


def test_an_unsafe_request_without_the_csrf_token_is_refused(strict, oils_picker):
    """A session cookie alone must not be enough to act.

    Without this, any page a picker visits could post to the WMS in their name
    while they are signed in.
    """
    sign_in(strict)

    response = strict.post("/api/shifts/clock-in")

    assert response.status_code == 403


def test_an_unsafe_request_with_the_csrf_token_is_allowed(strict, oils_picker):
    sign_in(strict)
    token = strict.cookies["wms_csrf"].value

    response = strict.post("/api/shifts/clock-in", HTTP_X_CSRFTOKEN=token)

    assert response.status_code == 200


def test_reading_needs_no_csrf_token(strict, oils_picker):
    """The picker app polls `/me` every 3 seconds; a token check on reads would
    cost something and protect nothing."""
    sign_in(strict)

    assert strict.get("/api/me").status_code == 200


def test_the_csrf_cookie_is_readable_by_the_app_and_the_session_cookie_is_not(
    strict, oils_picker
):
    """The SPA has to read the CSRF token to echo it back, so that cookie is
    deliberately not httpOnly. The session cookie must be, or a script that
    finds its way onto the page can steal the session itself."""
    sign_in(strict)

    assert strict.cookies["wms_csrf"]["httponly"] == ""
    assert strict.cookies["wms_session"]["httponly"] is True
    assert strict.cookies["wms_session"]["samesite"] == "Lax"


# --------------------------------------------------------------------------
# BR-54: one signed-in device per person
# --------------------------------------------------------------------------


def test_br54_signing_in_elsewhere_ends_the_first_session_over_the_wire(oils_picker):
    """The service-level rule is tested elsewhere; this is what the picker sees.

    The first phone must stop working immediately, not at its next expiry —
    otherwise two devices can hold one identity and BR-01's locking means
    nothing.
    """
    first = APIClient()
    sign_in(first)
    assert first.get("/api/me").status_code == 200

    second = APIClient()
    sign_in(second)

    assert second.get("/api/me").status_code == 200
    assert first.get("/api/me").status_code == 401, (
        "BR-54: the previous device must be signed out at once"
    )


def test_signing_out_ends_the_session(oils_picker):
    client = APIClient()
    sign_in(client)

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/me").status_code == 401


def test_signing_out_clears_the_stored_session_key(oils_picker):
    """`current_session_key` is what BR-54 deletes on the next sign-in. Leaving
    a stale key behind would make the next sign-in try to delete a session that
    belongs to nobody."""
    client = APIClient()
    sign_in(client)
    client.post("/api/auth/logout")

    oils_picker.refresh_from_db()
    assert oils_picker.current_session_key is None


def test_br85_changing_a_password_clears_the_forced_flag(oils_picker):
    """Seeded accounts start with a known password and must not keep it."""
    oils_picker.must_change_password = True
    oils_picker.save(update_fields=["must_change_password"])

    client = APIClient()
    assert sign_in(client).json()["mustChangePassword"] is True

    response = client.post(
        "/api/auth/password",
        {"currentPassword": "picker-pass-1", "newPassword": "a-fresh-password-9"},
        format="json",
    )

    assert response.status_code == 204
    oils_picker.refresh_from_db()
    assert oils_picker.must_change_password is False
    assert oils_picker.check_password("a-fresh-password-9")


def test_must_change_password_blocks_picking(api, oils_picker):
    """A login token used to claim and scan with a password everyone who can
    read the seed knows. `/me` still answers so both apps can show the change
    form; the rest waits."""
    oils_picker.must_change_password = True
    oils_picker.save(update_fields=["must_change_password"])

    sign_in(api)

    me = api.get("/api/me")
    assert me.status_code == 200
    assert me.json()["mustChangePassword"] is True

    clock = api.post("/api/shifts/clock-in")
    assert clock.status_code == 403
    assert clock.json()["error"]["code"] == "MUST_CHANGE_PASSWORD"

    orders = api.get("/api/orders")
    assert orders.status_code == 403
    assert orders.json()["error"]["code"] == "MUST_CHANGE_PASSWORD"

    logout = api.post("/api/auth/logout")
    assert logout.status_code == 204


def test_the_new_password_must_survive_django_validation(oils_picker):
    """Doc 02 §3 keeps Django's validators: eight characters, not a common
    password, not all digits."""
    client = APIClient()
    sign_in(client)

    response = client.post(
        "/api/auth/password",
        {"currentPassword": "picker-pass-1", "newPassword": "12345678"},
        format="json",
    )

    assert response.status_code == 400
    oils_picker.refresh_from_db()
    assert oils_picker.check_password("picker-pass-1"), "the old password must still work"


def test_a_deactivated_picker_loses_their_session_immediately(oils_picker, manager):
    """BR-86: the audit trail keeps the name, the phone in their pocket stops."""
    from apps.accounts.services import update_account

    client = APIClient()
    sign_in(client)
    assert client.get("/api/me").status_code == 200

    update_account(oils_picker, is_active=False, actor=manager)

    assert client.get("/api/me").status_code == 401
    assert User.objects.filter(pk=oils_picker.pk).exists()


@pytest.mark.parametrize(
    "weak,why",
    [
        ("12345678", "all digits"),
        ("password", "one of the most common passwords in use"),
        ("short1", "under eight characters"),
    ],
)
def test_a_weak_password_is_refused(oils_picker, weak, why):
    """`AUTH_PASSWORD_VALIDATORS` is configured, but Django only applies it
    where it is asked for — `set_password` hashes whatever it is handed.

    Nothing called `validate_password`, so the three validators in settings were
    decorative and BR-85's self-service change accepted any of these.
    """
    client = APIClient()
    sign_in(client)

    response = client.post(
        "/api/auth/password",
        {"currentPassword": "picker-pass-1", "newPassword": weak},
        format="json",
    )

    assert response.status_code == 400, f"{weak!r} should be refused: {why}"
    oils_picker.refresh_from_db()
    assert oils_picker.check_password("picker-pass-1"), "the old password must still work"


def test_a_manager_cannot_create_an_account_with_a_weak_password(manager):
    """The same validators, on the path a manager uses to onboard a picker."""
    from apps.accounts.models import Role, Team
    from apps.accounts.services import create_account
    from apps.common.errors import WmsError

    with pytest.raises(WmsError) as raised:
        create_account(
            username="newpicker",
            password="12345678",
            full_name="New Picker",
            role=Role.PICKER,
            team=Team.OILS,
            actor=manager,
        )

    assert raised.value.code == "VALIDATION_ERROR"
    assert not User.objects.filter(username="newpicker").exists()


def test_signing_in_twice_from_the_same_browser_succeeds(api, oils_picker):
    """BR-54 must not sign out the device that is doing the signing in.

    `sign_in` deletes the session named on the user record. When that session is
    the one the current request arrived on — the same browser signing in again
    without signing out first — the row is gone by the time `SessionMiddleware`
    tries to save it, Django raises `SessionInterrupted`, and the browser gets a
    400 with no error code in it.

    Found by using the app: the login screen is reachable with a live session,
    so re-submitting the form was enough. Every existing BR-54 test used two
    fresh requests, where the current session and the previous one are never the
    same object.
    """
    first = api.post(
        "/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json"
    )
    assert first.status_code == 200

    second = api.post(
        "/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json"
    )

    assert second.status_code == 200
    assert second.json()["user"]["id"] == oils_picker.pk


def test_signing_in_twice_from_one_browser_leaves_one_session(api, oils_picker):
    """The fix must not leak sessions, and must not cost BR-54.

    Django deliberately keeps the session key when the *same* user
    re-authenticates in the same browser — `django.contrib.auth.login` only
    cycles it when the session held no user, and flushes it when it held a
    different one. So the key surviving here is correct, not a leak: BR-54 is
    about a second **device**, and `test_br54_signing_in_signs_the_previous_
    device_out` covers that case with two separate requests.

    What matters is that one browser never accumulates rows.
    """
    for _ in range(3):
        response = api.post(
            "/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json"
        )
        assert response.status_code == 200

    oils_picker.refresh_from_db()

    assert Session.objects.count() == 1
    assert Session.objects.filter(session_key=oils_picker.current_session_key).exists()
