"""The one error envelope, and the absence of a sign-in throttle.

Doc 02 §5.3 replaces DRF's assorted error shapes with a single envelope carrying
a stable code and both languages. That only holds if *every* exception type maps
into it, so these walk the handler's branches rather than trusting the shape of
the two or three errors that happen to appear in other tests.

The sign-in path is here too, because it used to be throttled and deliberately
is not any more.
"""

import pytest
from django.core.cache import cache

from apps.common.errors import ERROR_CATALOG, WmsError, envelope, exception_handler

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_caches():
    """Nothing on this path counts any more, but the cache is shared and a stale
    entry from another test is not something these should be reading."""
    cache.clear()
    yield
    cache.clear()


def sign_in(api, username="gio", password="wrong"):
    return api.post(
        "/api/auth/login", {"username": username, "password": password}, format="json"
    )


# --------------------------------------------------------------------------
# There is no sign-in throttle — removed 4 September 2026
#
# One counted ten attempts per IP per fifteen minutes. In a warehouse on one
# connection every phone and both desks share that IP, so eight pickers
# fumbling a password at the start of a shift locked *each other* out and the
# person it stopped was never an attacker. Removed on the user's instruction.
#
# These two tests replace four that asserted the lockout. They are here so the
# removal is a decision the suite records rather than something that quietly
# stops being true — if a throttle is added back, it fails here and whoever adds
# it reads why it went.
# --------------------------------------------------------------------------


def test_sign_in_is_never_blocked_by_earlier_failures(api, oils_picker):
    """A picker who mistypes twenty times must still get to work on the
    twenty-first, immediately and with no wait."""
    for _ in range(20):
        assert sign_in(api).status_code == 401

    response = sign_in(api, password="picker-pass-1")

    assert response.status_code == 200


def test_a_wrong_password_is_always_401_and_never_429(api, oils_picker):
    """The refusal says the credentials were wrong, never "come back later".

    `RATE_LIMITED` stays in the catalogue — the envelope is shared and another
    endpoint may want it — but nothing on the sign-in path can produce it.
    """
    for _ in range(15):
        response = sign_in(api)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


# --------------------------------------------------------------------------
# Every exception type lands in the same envelope — doc 02 §5.3
# --------------------------------------------------------------------------


def test_an_unauthenticated_request_uses_the_envelope(api):
    response = api.get("/api/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_a_missing_route_parameter_target_uses_the_envelope(api, clocked_in):
    """A Django `Http404` must not render as an HTML page to an API client."""
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    response = api.get("/api/orders/999999")

    assert response.status_code == 404
    assert response["Content-Type"].startswith("application/json")
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_a_wrong_method_uses_the_envelope(api, clocked_in):
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    response = api.delete("/api/orders")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_django_permission_denied_maps_to_forbidden():
    from django.core.exceptions import PermissionDenied

    response = exception_handler(PermissionDenied(), {})

    assert response.status_code == 403
    assert response.data["error"]["code"] == "FORBIDDEN"


def test_an_unknown_exception_is_left_to_django(caplog):
    """Anything unrecognised must reach Django's own handling — and therefore
    the logs — rather than being flattened into a misleading 400."""
    assert exception_handler(ZeroDivisionError("boom"), {}) is None


# --------------------------------------------------------------------------
# The envelope itself
# --------------------------------------------------------------------------


def test_every_error_code_carries_both_languages():
    """Doc 02 §5.7: Georgian and English, and only the server knows the
    interpolated value — the holder's name, the excess, the units to re-shelve."""
    missing = [
        code
        for code, (_status, english, georgian) in ERROR_CATALOG.items()
        if not english.strip() or not georgian.strip()
    ]

    assert not missing, f"error codes missing a translation: {missing}"


def test_every_error_code_has_a_sensible_status():
    wrong = {
        code: status
        for code, (status, _e, _k) in ERROR_CATALOG.items()
        if not 400 <= status <= 599
    }

    assert not wrong, f"error codes with a non-error status: {wrong}"


def test_an_unknown_error_code_fails_loudly():
    """A typo in a code name must break in development, not ship a blank
    message to a picker standing at a shelf."""
    with pytest.raises(KeyError):
        envelope("NO_SUCH_CODE_EXISTS")


def test_a_domain_error_renders_its_interpolated_details():
    """BR-40's wording requirement: the excess is named, not merely refused."""
    error = WmsError("OVER_QUANTITY", {"multiplier": 20, "qtyRequired": 12, "excess": 8})

    body = error.as_envelope()["error"]

    assert body["code"] == "OVER_QUANTITY"
    assert "8" in body["message"]
    assert "8" in body["messageKa"]
    assert body["details"]["excess"] == 8
