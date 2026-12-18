"""Authorisation guards. Doc 02 §5.4, doc 04 guard letters.

Declared on the viewset, never scattered through view bodies:

    A  IsActiveAccount   everything except sign-in (BR-86)
    W  IsPicker
    M  IsManager         every manager route, and everything showing money (BR-33)
    C  IsClockedIn       every picker action, including reading the order list (BR-70)

Each raises a `WmsError` rather than returning False, so the client receives the
specific code doc 04 §8 promises instead of a bare 403.
"""

from rest_framework.permissions import BasePermission

from apps.common.errors import WmsError

# A person whose password was issued by somebody else (seed, hire, BR-95 reset)
# may still read `/me` — that is how both apps learn they must change it —
# change the password, and sign out. Everything else, including clock-in and
# claiming, waits. A login token used to pick with a password everyone who can
# read this repository knows.
_MUST_CHANGE_ALLOWED = frozenset(
    {
        "/api/me",
        "/api/auth/password",
        "/api/auth/logout",
    }
)


class IsActiveAccount(BasePermission):
    """Signed in, and the account has not been deactivated (BR-86)."""

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not (user and user.is_authenticated):
            raise WmsError("NOT_AUTHENTICATED")
        if not user.is_active:
            raise WmsError("ACCOUNT_DEACTIVATED")
        if user.must_change_password and request.path not in _MUST_CHANGE_ALLOWED:
            raise WmsError("MUST_CHANGE_PASSWORD")
        return True


class IsPicker(IsActiveAccount):
    def has_permission(self, request, view) -> bool:
        super().has_permission(request, view)
        if not request.user.is_picker:
            raise WmsError("FORBIDDEN")
        return True


class IsManager(IsActiveAccount):
    """BR-33: money and revenue are manager-only."""

    def has_permission(self, request, view) -> bool:
        super().has_permission(request, view)
        if not request.user.is_manager:
            raise WmsError("FORBIDDEN")
        return True


class IsClockedIn(IsPicker):
    """BR-70: clocking in gates everything, including reading the order list."""

    def has_permission(self, request, view) -> bool:
        super().has_permission(request, view)
        if request.user.open_shift is None:
            raise WmsError("NOT_CLOCKED_IN")
        return True
