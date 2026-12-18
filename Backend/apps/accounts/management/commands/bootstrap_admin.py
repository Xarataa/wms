"""`manage.py bootstrap_admin` — the first account on an empty database.

**The gap this closes.** `migrate` creates tables and no rows, and BR-67 allows
no self-registration: accounts are created by a manager, from the manager app,
which requires being signed in as a manager. On a machine nobody has seeded,
that is a closed loop — the login screen refuses every password because there is
no password in existence, and nothing on the screen can say so. It is the first
thing a new machine does, and it looked exactly like a broken build.

`seed` also creates a manager, and this is deliberately not that. `seed` builds a
demonstration warehouse — eight named pickers, a catalog, orders — which is the
wrong thing to put on a machine that is about to receive real data from 1C. This
creates one account and nothing else, so it is safe to run on every start,
including the start of a production container.

**It is also the Django superuser**, because `/admin/` is the other thing an
empty database locks you out of. BR-67 has no administrator tier and this does
not add one: the account's role is `manager`, exactly as `WmsUserManager`
already arranged for `createsuperuser`, and `is_staff` only decides whether
`/admin/` opens. Every API guard reads `role`.

Idempotent. A second run touches no password and reports what it found.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import Role, User

#: The default password, and the reason `must_change_password` is set with it.
#:
#: It is written in this file, which is in a repository, so "who knows this
#: password" is "everyone who can read the source". That is acceptable for the
#: five minutes between a container starting and somebody signing in, and not
#: for anything after — so an account created on this default is unusable until
#: its password is replaced. An operator who passes their own password has made
#: a different bargain, and is not forced to change it.
DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "change-me-2026"
DEFAULT_NAME = "WMS Admin"


class Command(BaseCommand):
    help = "Create the first manager account, so an empty database can be signed in to."

    def add_arguments(self, parser):
        parser.add_argument("--username", default=None)
        parser.add_argument("--password", default=None)
        parser.add_argument("--name", default=None, help="Full name, shown on screen.")

    @transaction.atomic
    def handle(self, *args, **options):
        from config.env import env_str

        # Flags win over the environment, and the environment over the
        # defaults. Compose passes the environment; a person at a shell passes
        # flags, and should not have to unset a variable to be listened to.
        username = options["username"] or env_str("WMS_ADMIN_USERNAME", DEFAULT_USERNAME)
        password = options["password"] or env_str("WMS_ADMIN_PASSWORD", DEFAULT_PASSWORD)
        full_name = options["name"] or env_str("WMS_ADMIN_NAME", DEFAULT_NAME)

        existing = User.objects.filter(username=username).first()
        if existing is not None:
            self._repair(existing)
            return

        first, _, last = full_name.partition(" ")
        user = User(
            username=username,
            first_name=first,
            last_name=last,
            # BR-14: a manager holds no team, and the check constraint enforces
            # it. BR-67: there is no third role to give this account.
            role=Role.MANAGER,
            team=None,
            is_staff=True,
            is_superuser=True,
            must_change_password=(password == DEFAULT_PASSWORD),
        )
        # `set_password` rather than `create_account`, and the difference is the
        # validators. This is the same bargain `seed` makes: a known starting
        # password that `must_change_password` retires at first use. Routing it
        # through `create_account` would reject the default for being seven
        # characters and leave a fresh machine with no account at all, which is
        # the exact failure this command exists to prevent.
        user.set_password(password)
        user.save()

        self.stdout.write(self.style.SUCCESS(f"Created manager {username!r}."))
        if password == DEFAULT_PASSWORD:
            self.stdout.write(
                f"  Sign in with  {username} / {password}  and change it when asked.\n"
                "  Set WMS_ADMIN_PASSWORD to start with your own instead."
            )

    def _repair(self, user: User) -> None:
        """A second run. Fix what would still lock somebody out; touch nothing else.

        **Never the password.** This runs on every container start, so resetting
        it here would silently undo the password change the first sign-in asked
        for, every time the machine restarted.

        The three flags are repaired because each of them alone is a locked
        door, and all three are reachable by ordinary use: BR-86 deactivating
        the last manager, or `is_staff` cleared from `/admin/` by somebody
        tidying up. `role` is repaired too — an account demoted to `picker`
        cannot administer anything, and the team must go with it or BR-14's
        check constraint refuses the row.
        """
        fixed = []
        if not user.is_active:
            user.is_active = True
            fixed.append("reactivated")
        if user.role != Role.MANAGER:
            user.role = Role.MANAGER
            user.team = None
            fixed.append("role=manager")
        if not user.is_staff:
            user.is_staff = True
            fixed.append("is_staff")
        if not user.is_superuser:
            user.is_superuser = True
            fixed.append("is_superuser")

        if fixed:
            user.save(update_fields=["is_active", "role", "team", "is_staff", "is_superuser"])
            self.stdout.write(
                self.style.SUCCESS(f"{user.username!r} already existed; {', '.join(fixed)}.")
            )
        else:
            self.stdout.write(f"{user.username!r} already exists. Password left alone.")
