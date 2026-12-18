"""Users and shifts. Doc 03 §4."""

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models import F, Q


class Role(models.TextChoices):
    PICKER = "picker", "Picker"
    MANAGER = "manager", "Manager"


class Team(models.TextChoices):
    OILS = "oils", "ზეთები"
    PARTS = "parts", "ნაწილები"


class WmsUserManager(UserManager):
    """Keeps `createsuperuser` compatible with BR-14.

    `role` has no database default, so the stock `create_superuser` writes an
    empty role and `ck_user_team_matches_role` rejects the row — the command
    fails outright. BR-67 allows no third role, so a superuser is simply a
    manager who also holds Django's staff flags: `role=manager`, no team.
    """

    def create_superuser(self, username, email=None, password=None, **extra):
        extra.setdefault("role", Role.MANAGER)
        extra.setdefault("team", None)
        return super().create_superuser(username, email, password, **extra)


class User(AbstractUser):
    """BR-14, BR-54, BR-67, BR-86.

    Two roles only, with no administrator tier (BR-67). `is_active` carries
    BR-86: accounts are deactivated, never deleted, so the audit trail can
    always resolve a name.
    """

    role = models.CharField(max_length=16, choices=Role.choices)
    team = models.CharField(max_length=16, choices=Team.choices, null=True, blank=True)
    # BR-54: sign-in deletes the session this names before creating a new one,
    # which signs the previous device out immediately.
    current_session_key = models.CharField(max_length=40, null=True, blank=True)
    # BR-85 is self-service, but a seeded account starts with a known password
    # and must not stay that way.
    must_change_password = models.BooleanField(default=False)

    objects = WmsUserManager()

    class Meta:
        constraints = [
            # BR-14: a picker has exactly one team; a manager has none.
            models.CheckConstraint(
                condition=(
                    Q(role="picker", team__isnull=False) | Q(role="manager", team__isnull=True)
                ),
                name="ck_user_team_matches_role",
            ),
        ]
        indexes = [models.Index(fields=["role", "is_active"], name="ix_user_role_active")]

    @property
    def is_picker(self) -> bool:
        return self.role == Role.PICKER

    @property
    def is_manager(self) -> bool:
        return self.role == Role.MANAGER

    @property
    def full_name(self) -> str:
        return self.get_full_name() or self.username

    @property
    def open_shift(self):
        """The open shift row, which *is* the clocked-in state (BR-70)."""
        return self.shifts.filter(clocked_out_at__isnull=True).first()

    @property
    def held_position(self):
        """The one pending position this picker holds, or None (BR-02)."""
        return self.held_positions.filter(status="pending").first()


class Shift(models.Model):
    """BR-04, BR-70.

    An open shift row is the clocked-in state; `IsClockedIn` tests for one.
    BR-04 blocks clock-out while a pending position exists, checked in the
    service because it spans two apps.
    """

    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="shifts")
    clocked_in_at = models.DateTimeField()
    clocked_out_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(clocked_out_at__isnull=True),
                name="uniq_one_open_shift_per_user",
            ),
            models.CheckConstraint(
                condition=(
                    Q(clocked_out_at__isnull=True)
                    | Q(clocked_out_at__gte=F("clocked_in_at"))
                ),
                name="ck_shift_out_after_in",
            ),
        ]
        indexes = [models.Index(fields=["user", "clocked_in_at"], name="ix_shift_user_in")]

    def __str__(self) -> str:
        return f"{self.user_id} @ {self.clocked_in_at:%Y-%m-%d %H:%M}"


class DeviceToken(models.Model):
    """A credential the picker's phone can hold. BR-54, BR-86.

    The manager app signs in with Django's session cookie and this is not
    involved. The picker app needs something else, and the reason is the native
    build rather than a preference: wrapped in Capacitor the app runs from
    `capacitor://localhost`, so every API call is cross-origin and `SameSite`
    makes the session cookie unreliable. Deciding this after the sign-in screen
    was written would mean rewriting it.

    **One row per person, enforced by the database** — that is BR-54, the same
    rule `current_session_key` carries for sessions, and the two are revoked
    together on every sign-in so a person holds exactly one live credential of
    either kind.

    The token itself is never stored. What is stored is its SHA-256, so a copy
    of the database yields nothing that can be replayed against the API. The
    plain value is returned once, by the sign-in response, and only the phone
    ever holds it again.

    `CASCADE` rather than the `PROTECT` used elsewhere: BR-86 never deletes an
    account, and if one were ever removed its credential is the one thing that
    must not outlive it. There is no audit value in a password.
    """

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="device_token")
    key_hash = models.CharField(max_length=64, unique=True)
    issued_at = models.DateTimeField()
    # Fixed at issue, matching `SESSION_COOKIE_AGE` and not extended by use.
    # Django's sessions do not slide either (`SESSION_SAVE_EVERY_REQUEST` is
    # false), so a phone and a desktop expire on the same schedule.
    #
    # There is deliberately no `last_used_at`. Writing one would mean a database
    # write on every authenticated request — `/me` alone is one per picker every
    # three seconds — and each would take SQLite's single exclusive write lock
    # away from the scans and claims that actually need it.
    expires_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["expires_at"], name="ix_token_expires")]

    def __str__(self) -> str:
        return f"token for {self.user_id}"
