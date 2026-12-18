"""Request and response shapes for auth, shifts, and accounts. Doc 04 §1, §5.1.

Serializers validate shape, not policy (doc 02 §4). Every rule they might look
like they are enforcing actually lives in `services.py`.
"""

from rest_framework import serializers

from apps.accounts.models import Role, Team, User
from apps.common.timeutils import iso


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=256, write_only=True)
    # The picker app asks for a device token; the manager app omits this
    # entirely and keeps the session cookie.
    #
    # Deliberately no `default=False`. A default lands in the OpenAPI document,
    # and `openapi-typescript` reads one as "the server always fills this in"
    # and generates the field as **required** — which would make the manager
    # app fail to compile over a field it has no interest in. `login_view`
    # reads the absence instead, which is the same answer with an honest
    # contract behind it.
    issueToken = serializers.BooleanField(required=False)


class PasswordChangeSerializer(serializers.Serializer):
    currentPassword = serializers.CharField(max_length=256, write_only=True)
    newPassword = serializers.CharField(max_length=256, min_length=8, write_only=True)


class CreatePickerSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=256, min_length=8, write_only=True)
    fullName = serializers.CharField(max_length=255)
    role = serializers.ChoiceField(choices=Role.choices, default=Role.PICKER)
    team = serializers.ChoiceField(choices=Team.choices, required=False, allow_null=True)


class TemporaryPasswordSerializer(serializers.Serializer):
    """BR-95. **The one response in this API that carries a live credential.**

    It is returned once, to the manager who asked for it, and stored nowhere in
    a readable form. There is no endpoint that reads it back — losing it means
    resetting again, which is cheap and is the right trade against keeping a
    password somewhere it can be looked up.
    """

    password = serializers.CharField()


class UpdatePickerSerializer(serializers.Serializer):
    fullName = serializers.CharField(max_length=255, required=False)
    team = serializers.ChoiceField(choices=Team.choices, required=False)
    isActive = serializers.BooleanField(required=False)


def user_summary(user: User) -> dict:
    return {
        "id": user.id,
        "fullName": user.full_name,
        "role": user.role,
        "team": user.team,
    }


def shift_summary(shift) -> dict | None:
    if shift is None:
        return None
    return {
        "id": shift.id,
        "clockedInAt": iso(shift.clocked_in_at),
        "clockedOutAt": iso(shift.clocked_out_at),
    }


def account_detail(user: User, stats: dict | None = None) -> dict:
    """One account row.

    `user.open_shift` costs a query, so list endpoints annotate
    `has_open_shift` onto the queryset instead; the property remains the
    fallback for callers holding a single user.
    """
    clocked_in = getattr(user, "has_open_shift", None)
    if clocked_in is None:
        clocked_in = user.open_shift is not None

    return {
        **user_summary(user),
        "username": user.username,
        "isActive": user.is_active,
        "mustChangePassword": user.must_change_password,
        "clockedIn": bool(clocked_in),
        "stats": stats or {},
    }


# --------------------------------------------------------------------------
# Response shapes
#
# Doc 02 §3.4: `drf-spectacular` emits the OpenAPI document that generates the
# frontend's TypeScript types, so a field renamed here must break the frontend
# build rather than fail silently at runtime. Endpoints that return plain dicts
# therefore declare their shape explicitly — a view missing from the schema is a
# view the frontend is not type-checked against.
# --------------------------------------------------------------------------


class UserSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    fullName = serializers.CharField()
    role = serializers.ChoiceField(choices=Role.choices)
    team = serializers.ChoiceField(choices=Team.choices, allow_null=True)


class ShiftSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    clockedInAt = serializers.CharField()
    clockedOutAt = serializers.CharField(allow_null=True)


class HeldPositionSerializer(serializers.Serializer):
    """BR-02 — null when the picker is free."""

    positionId = serializers.IntegerField()
    orderId = serializers.IntegerField()
    orderNumber = serializers.CharField()
    itemName = serializers.CharField()
    # BR-90: `key` identifies the product; brand and article are shown apart,
    # because the article on its own does not say which manufacturer's box the
    # picker is holding.
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    qtyRequired = serializers.IntegerField()
    qtyPicked = serializers.IntegerField()


class StatsSerializer(serializers.Serializer):
    """BR-51: positions completed, not units."""

    today = serializers.IntegerField()
    week = serializers.IntegerField()
    month = serializers.IntegerField()


class LoginResponseSerializer(serializers.Serializer):
    user = UserSummarySerializer()
    shift = ShiftSerializer(allow_null=True)
    mustChangePassword = serializers.BooleanField()
    # Present only when `issueToken` was asked for, and **this is the only time
    # it is ever sent** — the server keeps a hash and cannot reproduce it. A
    # client that loses it has to sign in again.
    token = serializers.CharField(allow_null=True)


class MeResponseSerializer(serializers.Serializer):
    user = UserSummarySerializer()
    shift = ShiftSerializer(allow_null=True)
    heldPosition = HeldPositionSerializer(allow_null=True)
    stats = StatsSerializer()
    # The first password was typed by a manager and said out loud, so two people
    # know it. This is what tells the app to ask for a new one before anything
    # else. It has to be here rather than only in the sign-in response: `/me` is
    # what the app reads after a reload, and a state that survives only in
    # memory is a prompt somebody skips by pressing refresh.
    mustChangePassword = serializers.BooleanField()


class ShiftResponseSerializer(serializers.Serializer):
    shift = ShiftSerializer(allow_null=True)


class AccountDetailSerializer(UserSummarySerializer):
    username = serializers.CharField()
    isActive = serializers.BooleanField()
    mustChangePassword = serializers.BooleanField()
    clockedIn = serializers.BooleanField()
    stats = StatsSerializer()
