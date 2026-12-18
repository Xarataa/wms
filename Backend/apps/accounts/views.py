"""Auth, shift, and account endpoints. Doc 04 §1.

Views are thin by design (doc 02 §4): parse, authorize, call one service
function, serialize the result. No rule logic lives here.
"""

from django.middleware.csrf import get_token
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.accounts import services
from apps.accounts.serializers import (
    LoginResponseSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    ShiftResponseSerializer,
    shift_summary,
    user_summary,
)
from apps.common.permissions import IsPicker


# **There is no sign-in throttle, and that is a decision rather than an
# oversight.** One counted attempts per IP over fifteen minutes. In a warehouse
# on one connection, every phone and both desks share that IP — so eight pickers
# fumbling a password at the start of a shift locked *each other* out, and the
# person it stopped was never an attacker. Removed on the user's instruction on
# 4 September 2026, knowingly: `BR-54` still allows one live credential per
# person, `BR-86` still closes accounts, and passwords are still Argon2 and
# still validated. What is gone is the counter. See doc 06 §3.
@extend_schema(request=LoginSerializer, responses=LoginResponseSerializer)
@api_view(["POST"])
@permission_classes([AllowAny])
def login_view(request):
    """POST /auth/login — BR-54 signs the previous device out."""
    body = LoginSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    user, token = services.sign_in(
        request,
        body.validated_data["username"],
        body.validated_data["password"],
        # Absent for the manager app, which never asks. See the serializer.
        issue_device_token=body.validated_data.get("issueToken", False),
    )
    response = Response(
        {
            "user": user_summary(user),
            "shift": shift_summary(user.open_shift),
            "mustChangePassword": user.must_change_password,
            # Null for the manager app, which never asks for one.
            "token": token,
        }
    )
    # The SPA reads this cookie and echoes it in X-CSRFToken. Not needed by a
    # token client, which is exempt from CSRF entirely, and harmless there.
    get_token(request)
    return response


@extend_schema(request=None, responses={204: None})
@api_view(["POST"])
def logout_view(request):
    services.sign_out(request)
    return Response(status=204)


@extend_schema(request=PasswordChangeSerializer, responses={204: None})
@api_view(["POST"])
def change_password_view(request):
    """POST /auth/password — BR-85, self-service."""
    body = PasswordChangeSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    services.change_password(
        request.user,
        body.validated_data["currentPassword"],
        body.validated_data["newPassword"],
        request=request,
    )
    return Response(status=204)


@extend_schema(request=None, responses=ShiftResponseSerializer)
@api_view(["POST"])
@permission_classes([IsPicker])
def clock_in_view(request):
    """POST /shifts/clock-in — BR-70 gates everything behind this."""
    shift = services.clock_in(request.user)
    return Response({"shift": shift_summary(shift)})


@extend_schema(request=None, responses=ShiftResponseSerializer)
@api_view(["POST"])
@permission_classes([IsPicker])
def clock_out_view(request):
    """POST /shifts/clock-out — 409 HOLDING_POSITION while a position is held (BR-04)."""
    shift = services.clock_out(request.user)
    return Response({"shift": shift_summary(shift)})
