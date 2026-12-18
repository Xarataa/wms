"""`manage.py reset_password <username>` — the way back in when nobody can sign in.

BR-95's screen answers every ordinary case: a picker forgets, a manager resets
it; a manager forgets, the other manager resets it. The client has two managers, so
that covers it until the day it does not — **both locked out at once, and there
is no screen left to fix it from.** Neither BR-86 nor anything else deletes an
account, so the accounts are all still there; what is missing is any way to
prove who you are.

This is that way, and it deliberately requires something no attacker on the
network has: **a shell on the server**. Somebody who already has that can read
the database and edit the code, so a command that sets a password grants them
nothing they did not have — while a recovery code mailed nowhere, or a security
question about a first pet, would be a permanent weakness for a case that may
never happen.

`django-admin changepassword` exists and is not this. It prompts for a password
on a terminal — awkward over a phone line at seven in the morning — and it
leaves `must_change_password` alone, so whatever the person on the far end typed
survives for ever. This prints a temporary one and forces its replacement, which
is the same shape as the screen and the same rule.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.accounts import services
from apps.accounts.models import Role, User


class Command(BaseCommand):
    help = "Issue a temporary password for one account. For when no manager can sign in."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument(
            "--reactivate",
            action="store_true",
            help="Reopen the account first if BR-86 closed it.",
        )

    def handle(self, *args, **options):
        username = options["username"]
        user = User.objects.filter(username=username).first()
        if user is None:
            # Every username, so somebody reading a name off a phone can find
            # the one they meant. This runs on the server console; there is
            # nobody here to keep them from.
            known = ", ".join(User.objects.order_by("username").values_list("username", flat=True))
            raise CommandError(f"No account named {username!r}. Accounts: {known}")

        if not user.is_active:
            if not options["reactivate"]:
                raise CommandError(
                    f"{username} is deactivated (BR-86). A password would not let them in. "
                    f"Re-run with --reactivate if reopening the account is what you meant."
                )
            user.is_active = True
            user.save(update_fields=["is_active"])
            self.stdout.write(f"Reopened {username}.")

        # **`actor=None`, and it has to be.** Nobody is signed in — that is the
        # situation this exists for — so the audit row records the reset with no
        # actor, which is exactly what happened and is distinguishable from a
        # manager doing it from the screen. Naming the user as their own actor
        # would also trip `CANNOT_RESET_SELF`, and rightly: that guard is about
        # a signed-in person changing their own password without knowing the old
        # one, which is not what this is.
        password = services.reset_password(user, actor=None)

        self.stdout.write("")
        self.stdout.write(f"  {username}   {password}")
        self.stdout.write("")
        self.stdout.write(
            "Shown once. They must change it at their next sign-in, and every "
            "phone or desk this account was signed in on has been signed out."
        )
        if user.role == Role.MANAGER:
            self.stdout.write("This is a manager account.")
