"""Accounts in the admin. Writable — and the only writable page in the whole site.

`apps/common/admin.py` explains why everything else is read-only: business rules
live in `services.py`, and an editable admin is a second, unaudited way into the
database that skips BR-02's one-position lock, BR-58's box expansion, the
append-only audit log, and the outbox event 1C is waiting for.

**Accounts are the exception, because they are the one thing the read-only rule
made unreachable.** BR-67 allows no self-registration; accounts are created by a
manager from the manager app; and the manager app requires being signed in as a
manager. On a machine where no manager exists yet, that is a closed loop, and
the admin was the obvious place to break it and could not.

So this page writes — **but not to the ORM.** Every button here calls the same
function in `services.py` that the manager screen calls: `create_account` for
add, `update_account` for change, `reset_password` for the action. BR-14's team
rule, Argon2 through `validate_password`, `must_change_password`, BR-54's
credential revocation, BR-86's release of a held position, and the audit row all
happen because the service does them, not because this file remembered to.

`Shift` and `DeviceToken` stay read-only below. Neither is a way in, and both
are states the system computes rather than facts a person edits.
"""

from django import forms
from django.contrib import admin, messages

from apps.accounts import services as account_services
from apps.accounts.models import DeviceToken, Role, Shift, Team, User
from apps.common.admin import ReadOnlyAdmin
from apps.common.errors import WmsError


class AccountCreationForm(forms.ModelForm):
    """Add an account. The fields `create_account` asks for, and no others.

    `full_name` rather than first/last, because that is the argument the service
    takes and how the warehouse says a name — it splits on the first space, the
    same way everywhere.
    """

    full_name = forms.CharField(label="Full name", max_length=150)
    # `password1`, not `password`: `password` is a real field on the model, and
    # a form field of that name would put the plain text where the Argon2 hash
    # belongs the moment anything saved the instance directly.
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput,
        help_text=(
            "At least 8 characters, and not a common one — the same validators "
            "the manager screen applies. The account must change it at first "
            "sign-in, so read it out and forget it."
        ),
    )

    class Meta:
        model = User
        fields = ("username", "role", "team")

    def clean_password1(self):
        """The `AUTH_PASSWORD_VALIDATORS`, run where a form can show them.

        `create_account` runs them too and is the real guard — this is not a
        substitute for it. But it raises from `save_model`, which is past
        validation: the page would come back with an empty form and a red
        banner rather than "this password is too short" under the box. Django's
        own `validate_password` is called rather than the private helper in
        `services.py`, and without a user, because there is not one yet; the
        service's user-aware pass still runs a moment later.
        """
        from django.contrib.auth.password_validation import validate_password

        password = self.cleaned_data["password1"]
        validate_password(password)
        return password

    def clean(self):
        """BR-14, checked here so the message lands on the field.

        `create_account` refuses the same combinations, and would — but from
        `save_model`, which is past the point where a form can show an error
        next to the box that caused it.
        """
        cleaned = super().clean()
        role, team = cleaned.get("role"), cleaned.get("team")
        if role == Role.PICKER and team not in Team.values:
            self.add_error("team", "A picker belongs to exactly one team (BR-14).")
        if role == Role.MANAGER and team:
            self.add_error("team", "A manager holds no team (BR-14).")
        return cleaned


class AccountChangeForm(forms.ModelForm):
    """Change an account. Deliberately four fields.

    No `username` — it is what the audit log records and what a picker types,
    and renaming it would silently re-point neither. No `password` either:
    BR-85 makes changing one self-service, and the way to hand somebody a new
    one is the temporary-password action, which revokes their credentials at the
    same time. A box here that set a hash would do neither.
    """

    full_name = forms.CharField(label="Full name", max_length=150, required=False)

    class Meta:
        model = User
        fields = ("team", "is_active", "is_staff", "is_superuser")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["full_name"].initial = self.instance.get_full_name()


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("username", "first_name", "last_name", "role", "team", "is_active", "is_staff")
    list_filter = ("role", "team", "is_active", "is_staff", "must_change_password")
    search_fields = ("username", "first_name", "last_name")
    actions = ["issue_temporary_password"]

    add_form = AccountCreationForm
    form = AccountChangeForm

    def get_form(self, request, obj=None, **kwargs):
        kwargs["form"] = self.add_form if obj is None else self.form
        return super().get_form(request, obj, **kwargs)

    # BR-86: accounts are deactivated, never deleted, so the audit trail can
    # always resolve a name. The tick box on the change page is the supported
    # way, and it goes through `update_account`, which also signs the person out
    # and hands back whatever they were holding. A row deleted from here would
    # do none of that and would orphan every audit entry pointing at it.
    def has_delete_permission(self, request, obj=None) -> bool:
        return False

    def save_model(self, request, obj, form, change):
        """Never `obj.save()`. Always the service.

        A `WmsError` from one of the guards is reported as a message rather than
        raised: `save_model` is past form validation, and letting it propagate
        turns "you cannot deactivate yourself" into a 500 page. Nothing is
        written on that path, because the write is the service's and it did
        not happen.
        """
        try:
            if change:
                self._apply_change(request, obj, form)
            else:
                self._apply_create(request, obj, form)
        except WmsError as exc:
            messages.error(request, f"Refused: {exc.message} Nothing was changed.")

    def _apply_create(self, request, obj, form) -> None:
        created = account_services.create_account(
            username=form.cleaned_data["username"],
            password=form.cleaned_data["password1"],
            full_name=form.cleaned_data["full_name"],
            role=form.cleaned_data["role"],
            team=form.cleaned_data.get("team") or None,
            actor=request.user,
        )
        # The admin writes its log entry and builds its redirect from `obj`,
        # which the service did not create and so has no primary key. Without
        # this the page 500s on a save that in fact succeeded.
        obj.pk = created.pk

    def _apply_change(self, request, obj, form) -> None:
        # Re-read rather than using `obj`, which the form has already mutated.
        # `update_account` compares the requested state against the stored one —
        # handed an instance where the two are already the same, its BR-86
        # branch would not run and a deactivated picker would keep their token.
        stored = User.objects.get(pk=obj.pk)
        data = form.cleaned_data

        account_services.update_account(
            stored,
            full_name=data.get("full_name") or None,
            team=data.get("team") or None,
            is_active=data.get("is_active"),
            actor=request.user,
        )

        # Django's own flags, which no business rule speaks to: `is_staff`
        # decides whether this page opens at all, and BR-67 is about `role`.
        # Saved separately so a change to them cannot ride into the service.
        stored.is_staff = data.get("is_staff", stored.is_staff)
        stored.is_superuser = data.get("is_superuser", stored.is_superuser)
        stored.save(update_fields=["is_staff", "is_superuser"])

        released = getattr(stored, "released_position", None)
        if released is not None:
            # Units may be on a trolley belonging to somebody who has gone home.
            # Worth saying out loud rather than leaving to be discovered.
            messages.warning(
                request,
                f"Position {released.pk} was released and is back in the queue — "
                f"{released.qty_picked} already picked.",
            )

    @admin.action(description="Issue a temporary password (BR-95)")
    def issue_temporary_password(self, request, queryset):
        """The same thing the manager screen's button does, shown once.

        One account at a time. The password is only ever displayed, so a bulk
        run would put five credentials in one banner for somebody to scroll
        past — and the point of the format is that it can be read aloud to one
        person standing in front of you.
        """
        if queryset.count() != 1:
            self.message_user(request, "Select exactly one account.", level=messages.ERROR)
            return

        user = queryset.first()
        try:
            password = account_services.reset_password(user, actor=request.user)
        except WmsError as exc:
            self.message_user(request, f"Refused: {exc.message}", level=messages.ERROR)
            return

        self.message_user(
            request,
            f"{user.username}: {password} — shown once. They must change it at "
            "next sign-in, and every phone or desk they were signed in on is "
            "now signed out.",
            level=messages.WARNING,
        )


@admin.register(Shift)
class ShiftAdmin(ReadOnlyAdmin):
    """An open shift row *is* the clocked-in state (BR-70), so deleting one
    here would clock a picker out from under their own phone."""

    list_display = ("user", "clocked_in_at", "clocked_out_at")
    list_filter = ("user__team",)
    search_fields = ("user__username",)
    date_hierarchy = "clocked_in_at"
    list_select_related = ("user",)


@admin.register(DeviceToken)
class DeviceTokenAdmin(ReadOnlyAdmin):
    """Who is signed in on a phone, and until when. BR-54.

    The hash is excluded because nothing good comes of putting a credential's
    verifier on screen where it can be copied into a ticket. Revoking is not
    done here — deleting the row from under a picker mid-shift would look to
    them like the app breaking. Deactivating the account (BR-86) is the
    supported way, and it revokes this.
    """

    list_display = ("user", "issued_at", "expires_at")
    search_fields = ("user__username",)
    list_select_related = ("user",)

    def get_readonly_fields(self, request, obj=None):
        return [name for name in super().get_readonly_fields(request, obj) if name != "key_hash"]

    def get_exclude(self, request, obj=None):
        return ["key_hash"]
