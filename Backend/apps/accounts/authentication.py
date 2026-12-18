"""How the picker's phone proves who it is. Doc 02 §5.5, BR-54.

`Authorization: Bearer <token>`, checked against `DeviceToken`. The manager app
does not use this and is unaffected — it keeps the session cookie, and both
credentials are revoked together on sign-in so BR-54 holds across the two.

**The term renews as the app is used** (BR-96), so a picker signs in once rather
than every week. It renews at most once a day, which is a write budget rather
than a security decision: see `_slide_expiry`.

**A bad token is treated as no token at all**, not as its own failure. Whatever
the reason — expired, revoked by a sign-in on another phone, or never valid —
the answer the app needs is the same one it already handles: `NOT_AUTHENTICATED`
from `IsActiveAccount`, which sends the picker to the sign-in screen. Inventing
a second code would give the same situation two designed states, and doc 05 §1
asks for one per code, not one per cause.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from rest_framework.authentication import BaseAuthentication

from apps.accounts.models import DeviceToken, User
from apps.common.timeutils import now

SCHEME = "Bearer"


def hash_token(raw: str) -> str:
    """SHA-256 of the token as it travels.

    Not a password hash, and deliberately not a slow one: this runs on every
    authenticated request, and a 43-character value from `secrets` has nothing a
    dictionary attack can shorten. Slowing it down would only slow the warehouse.
    """
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_token(user: User) -> str:
    """Replace this person's token and return the new one in plain text.

    Called only from `services.sign_in`, which revokes the previous session in
    the same breath. The plain value is returned once and never stored.

    **`DEVICE_TOKEN_MAX_AGE_SECONDS`, not `SESSION_COOKIE_AGE`** (BR-96). The
    two used to be one number and they answer different questions — a browser on
    a desk against a phone carried into the aisles every morning. See the
    setting.
    """
    raw = secrets.token_urlsafe(32)
    issued = now()
    DeviceToken.objects.update_or_create(
        user=user,
        defaults={
            "key_hash": hash_token(raw),
            "issued_at": issued,
            "expires_at": issued + timedelta(seconds=settings.DEVICE_TOKEN_MAX_AGE_SECONDS),
        },
    )
    return raw


def _slide_expiry(token: DeviceToken) -> None:
    """BR-96: using the app keeps you signed in. **At most one write a day.**

    The expiry is pushed back to a full term from now — but only once the
    current one has drifted more than `DEVICE_TOKEN_REFRESH_AFTER_SECONDS` from
    where a fresh one would sit. A picker scanning all morning therefore causes
    one write, not one per scan.

    **That budget is the whole design.** This runs inside `authenticate`, on
    every authenticated request, and doc 02 §3.1 opens transactions in IMMEDIATE
    mode: a write here on every request would take SQLite's single exclusive
    write lock away from the scans and claims eight pickers are making — `/me`
    alone is one request per picker every three seconds. `DeviceToken` carries a
    note saying exactly this, which is why it had no `last_used_at`. Sliding
    once a day is that note honoured rather than overruled.

    `update(...)` on a filtered queryset, deliberately: one `UPDATE` statement,
    no `SELECT` first, no model save, and nothing else on the row to lose a race
    over. Two requests arriving together write the same value.
    """
    full_term = timedelta(seconds=settings.DEVICE_TOKEN_MAX_AGE_SECONDS)
    fresh = now() + full_term
    if fresh - token.expires_at < timedelta(
        seconds=settings.DEVICE_TOKEN_REFRESH_AFTER_SECONDS
    ):
        return
    DeviceToken.objects.filter(pk=token.pk).update(expires_at=fresh)


def revoke_token(user: User) -> None:
    DeviceToken.objects.filter(user=user).delete()


class DeviceTokenAuthentication(BaseAuthentication):
    """Reads the bearer token. Returns `(user, token)` or `None`."""

    def authenticate(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        scheme, _, raw = header.partition(" ")
        if scheme != SCHEME or not raw.strip():
            return None

        token = (
            DeviceToken.objects.select_related("user")
            .filter(key_hash=hash_token(raw.strip()), expires_at__gt=now())
            .first()
        )
        if token is None:
            return None

        # BR-96: the term renews with use, so a picker who works normally signs
        # in once. Rate-limited to one write a day — see `_slide_expiry`.
        _slide_expiry(token)

        # A deactivated account is not rejected here. `IsActiveAccount` already
        # answers that with `ACCOUNT_DEACTIVATED`, which is the designed state
        # and says something different to the person holding the phone than
        # "sign in again" does (BR-86).
        return token.user, token

    def authenticate_header(self, request) -> str:
        # Without this DRF answers an unauthenticated request with 403 rather
        # than 401. The error envelope carries its own status, but the header is
        # what a native HTTP client reads.
        return SCHEME
