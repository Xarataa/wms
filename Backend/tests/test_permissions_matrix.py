"""Every route, every identity. Doc 04 guards, doc 02 §5.4.

Doc 04 marks each route with the guards it must enforce: `A` authenticated,
`W` picker, `M` manager, `C` clocked in, `S` 1C shared secret. Individual tests
cover individual rules; this walks the **whole surface** so a route added later
cannot quietly ship without a guard.

It also fails on any `5xx`, because an unauthenticated request must never be
able to crash a view — a 500 leaks a stack trace under DEBUG and tells an
attacker the endpoint exists.
"""

import re

import pytest
from django.urls import get_resolver

pytestmark = pytest.mark.django_db

PUBLIC = {"/api/auth/login", "/api/health"}


def routes():
    found = []
    for pattern in get_resolver().url_patterns:
        raw = str(getattr(pattern, "pattern", ""))
        if not raw.startswith("api/") or raw in ("api/schema", "api/docs"):
            continue
        found.append("/" + re.sub(r"<[^:>]+:[^>]+>", "1", raw))
    return sorted(found)


def guard_for(path: str) -> str:
    if path in PUBLIC:
        return "public"
    if path.startswith("/api/1c/"):
        return "secret"
    if path.startswith("/api/manager/"):
        return "manager"
    return "auth"


def probe(client, path):
    """Return the status codes this identity gets for GET and POST."""
    codes = {}
    for verb in ("get", "post"):
        response = getattr(client, verb)(path, {}, format="json")
        codes[verb] = response.status_code
    return codes


def succeeded(codes) -> bool:
    return any(200 <= c < 300 for c in codes.values())


def crashed(codes) -> bool:
    return any(c >= 500 for c in codes.values())


def test_no_route_is_reachable_anonymously(api):
    """Everything except sign-in and health demands authentication."""
    reachable = []
    for path in routes():
        if guard_for(path) == "public":
            continue
        if succeeded(probe(api, path)):
            reachable.append(path)

    assert not reachable, f"reachable without signing in: {reachable}"


def test_no_route_crashes_for_an_anonymous_caller(api):
    """A 5xx from an unauthenticated request leaks a stack trace under DEBUG."""
    crashing = {}
    for path in routes():
        codes = probe(api, path)
        if crashed(codes):
            crashing[path] = codes

    assert not crashing, f"5xx responses to anonymous callers: {crashing}"


def test_a_picker_cannot_reach_any_manager_route(api, clocked_in):
    """BR-33 and doc 02 §5.4: `IsManager` guards every manager endpoint, and
    everything showing money."""
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    reachable = []
    for path in routes():
        if guard_for(path) != "manager":
            continue
        if succeeded(probe(api, path)):
            reachable.append(path)

    assert not reachable, f"a picker reached manager routes: {reachable}"


def test_no_session_reaches_the_1c_endpoints(api, manager, clocked_in):
    """The 1C surface is guarded by a shared secret (BR-66), not by a session.

    A signed-in manager is still not 1C, so a session must not open these.
    """
    api.post("/api/auth/login", {"username": "nino", "password": "manager-pass-1"}, format="json")

    reachable = []
    for path in routes():
        if guard_for(path) != "secret":
            continue
        if succeeded(probe(api, path)):
            reachable.append(path)

    assert not reachable, f"1C routes opened by a session: {reachable}"


def test_a_picker_who_has_not_clocked_in_reaches_nothing_but_me(api, oils_picker):
    """BR-70 gates every picker action, including reading the order list.

    `/me` is the deliberate exception: it is the response that tells the picker
    they need to clock in.
    """
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    allowed_off_shift = {
        "/api/me",
        # A picker's own past months (BR-51). Off-shift on purpose, for the same
        # reason as `/me`: BR-70 gates *warehouse work* — reading the order list,
        # claiming, scanning — and looking at your own history is not work. A
        # picker checking last month before they clock in changes nothing and
        # reveals nothing that is not already theirs.
        "/api/me/activity",
        "/api/auth/logout",
        "/api/auth/password",
        "/api/shifts/clock-in",
        "/api/notifications",
        "/api/push/subscribe",
        "/api/stock",
        "/api/health",
        "/api/auth/login",
    }

    leaked = []
    for path in routes():
        if guard_for(path) != "auth" or path in allowed_off_shift:
            continue
        if succeeded(probe(api, path)):
            leaked.append(path)

    assert not leaked, f"BR-70: reachable before clocking in: {leaked}"
