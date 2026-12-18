"""The permission classes and the environment parsing beneath everything.

Doc 02 §5.4 puts the guards in DRF permission classes "declared on the viewset,
never scattered through view bodies", so these are the single place each rule is
decided — and two of their branches had no test.

`config/env.py` is here for the same reason `config/settings/prod.py` is: a
misparsed environment variable is silent, and the first sign of it is a
production machine behaving unlike every developer's laptop.
"""

import pytest

from apps.common.errors import WmsError
from apps.common.permissions import IsActiveAccount, IsClockedIn, IsManager, IsPicker
from config.env import env_bool, env_int, env_list, env_str

pytestmark = pytest.mark.django_db


class Request:
    """The two attributes the permission classes actually read."""

    def __init__(self, user):
        self.user = user


# --------------------------------------------------------------------------
# BR-86: deactivation takes effect even on a session that is already open
# --------------------------------------------------------------------------


def test_br86_a_deactivated_account_is_refused_mid_session(oils_picker):
    """`update_account` signs the person out, but the guard is what makes that
    safe: if a session ever outlives the deactivation, every request it carries
    must still be refused."""
    oils_picker.is_active = False

    with pytest.raises(WmsError) as raised:
        IsActiveAccount().has_permission(Request(oils_picker), None)

    assert raised.value.code == "ACCOUNT_DEACTIVATED"
    assert raised.value.status == 403


def test_an_anonymous_caller_is_refused_by_the_base_guard():
    from django.contrib.auth.models import AnonymousUser

    with pytest.raises(WmsError) as raised:
        IsActiveAccount().has_permission(Request(AnonymousUser()), None)

    assert raised.value.code == "NOT_AUTHENTICATED"


# --------------------------------------------------------------------------
# Role guards — doc 02 §5.4
# --------------------------------------------------------------------------


def test_a_manager_is_refused_by_the_picker_guard(manager):
    """BR-67 has two roles and no hierarchy: a manager is not a picker with
    extra powers, so picking routes are closed to them."""
    with pytest.raises(WmsError) as raised:
        IsPicker().has_permission(Request(manager), None)

    assert raised.value.code == "FORBIDDEN"


def test_a_picker_is_refused_by_the_manager_guard(oils_picker):
    """BR-33: everything showing money is manager-only."""
    with pytest.raises(WmsError) as raised:
        IsManager().has_permission(Request(oils_picker), None)

    assert raised.value.code == "FORBIDDEN"


def test_br70_the_clocked_in_guard_refuses_a_picker_off_shift(oils_picker):
    with pytest.raises(WmsError) as raised:
        IsClockedIn().has_permission(Request(oils_picker), None)

    assert raised.value.code == "NOT_CLOCKED_IN"


def test_br70_the_clocked_in_guard_admits_a_picker_on_shift(clocked_in):
    assert IsClockedIn().has_permission(Request(clocked_in), None) is True


# --------------------------------------------------------------------------
# Environment parsing — doc 02 §11 configures everything this way
# --------------------------------------------------------------------------


def test_a_missing_variable_falls_back_to_its_default(monkeypatch):
    monkeypatch.delenv("WMS_TEST_VALUE", raising=False)

    assert env_str("WMS_TEST_VALUE", "fallback") == "fallback"
    assert env_int("WMS_TEST_VALUE", 7) == 7
    assert env_bool("WMS_TEST_VALUE", True) is True
    assert env_list("WMS_TEST_VALUE", ["a"]) == ["a"]


@pytest.mark.parametrize("raw,expected", [("true", True), ("1", True), ("false", False)])
def test_booleans_are_read_from_the_environment(monkeypatch, raw, expected):
    """`DEBUG=false` must not be truthy just because it is a non-empty string —
    that single mistake would ship a production machine in debug mode."""
    monkeypatch.setenv("WMS_TEST_VALUE", raw)

    assert env_bool("WMS_TEST_VALUE", not expected) is expected


def test_integers_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("WMS_TEST_VALUE", "45")

    assert env_int("WMS_TEST_VALUE", 1) == 45


def test_lists_are_split_and_stripped(monkeypatch):
    """`ALLOWED_HOSTS` and the CORS origins arrive comma-separated, and a stray
    space would produce a host that never matches."""
    monkeypatch.setenv("WMS_TEST_VALUE", "localhost, 127.0.0.1 ,[::1]")

    assert env_list("WMS_TEST_VALUE", []) == ["localhost", "127.0.0.1", "[::1]"]
