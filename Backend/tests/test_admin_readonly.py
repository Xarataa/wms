"""The Django admin, and the fact that it cannot write. Module 10.

The admin is a second route into the database that bypasses `services.py` and
every rule in it — BR-02's one-position lock, BR-58's box expansion, the
append-only audit log, the outbox event 1C is waiting for. It is registered
read-only for that reason, and read-only is the kind of property that decays
silently: someone adds a model, forgets the base class, and there is now an
editable form for orders that nobody meant to ship.

So these tests do not check that a flag is set. They drive the actual admin
over HTTP, and they enumerate the registry rather than naming models, so a
model added in module 11 is covered the day it appears.

**`accounts.User` is the one exception, and it is named rather than skipped.**
BR-67 allows no self-registration, so every account is created by a manager from
the manager app, which requires already being a manager — on an empty database
that is a closed loop, and it is what made a freshly built machine reject every
password with nothing on screen to say why. The account pages therefore write.
What they do not do is write to the ORM: the second half of this file drives
them over HTTP and checks that each one went through `accounts/services.py` —
Argon2, BR-14, `must_change_password`, BR-54's revocation, BR-86's refusal to
delete. An admin page that started saving directly would pass none of them.
"""

import io

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from PIL import Image

from apps.common.admin import ReadOnlyAdmin

pytestmark = pytest.mark.django_db


#: The models whose admin pages are allowed to write, and the only ones.
#:
#: A set rather than a skip mark, so adding a second writable admin is an edit
#: to this line — visible in a diff, next to the reason it must not happen
#: casually — rather than a decorator on a test nobody reads.
WRITABLE_MODELS = {"accounts.User"}


def _registered(*, writable: bool = False):
    """Registered models, as pytest params. Read-only ones unless asked."""
    return [
        pytest.param(model, site_admin, id=model._meta.label)
        for model, site_admin in admin.site._registry.items()
        if (model._meta.label in WRITABLE_MODELS) is writable
    ]


def _all_registered():
    return _registered() + _registered(writable=True)


@pytest.fixture
def staff_client(db):
    """A superuser, which is the only kind of account that reaches the admin.

    `WmsUserManager.create_superuser` sets `role=manager` so BR-14's check
    constraint is satisfied — without that override this fixture cannot even
    be built, which is a bug this codebase has already had once.
    """
    user = get_user_model().objects.create_superuser(
        username="admin-nino", password="admin-pass-long-1"
    )
    client = Client(SERVER_NAME="localhost")
    client.force_login(user)
    return client


def _url(model, view: str, *args) -> str:
    meta = model._meta
    return reverse(f"admin:{meta.app_label}_{meta.model_name}_{view}", args=args)


# --------------------------------------------------------------------------
# Nothing is missing, and nothing is writable
# --------------------------------------------------------------------------


def test_every_model_in_the_project_is_registered():
    """A model nobody registered is invisible at 3am when it is the one holding
    the answer. Django's own auth and session models are not ours to register."""
    from django.apps import apps as django_apps

    ours = {
        model
        for config in django_apps.get_app_configs()
        if config.name.startswith("apps.")
        for model in config.get_models()
    }

    assert ours - set(admin.site._registry) == set()


@pytest.mark.parametrize("model,site_admin", _registered())
def test_no_registered_model_can_be_written_through_the_admin(model, site_admin, rf):
    """Three separate refusals, because Django asks three separate questions.

    Answering only `has_change_permission` would leave the "Add" button and the
    bulk-delete action working — which is how an admin that looks read-only
    still deletes rows.
    """
    request = rf.get("/admin/")
    request.user = get_user_model()(username="x", role="manager", is_superuser=True)

    assert site_admin.has_add_permission(request) is False
    assert site_admin.has_change_permission(request) is False
    assert site_admin.has_delete_permission(request) is False
    assert site_admin.actions in (None, [])


@pytest.mark.parametrize("model,site_admin", _registered())
def test_every_field_is_read_only(model, site_admin, rf):
    """Belt and braces over the permission refusals: a subclass that one day
    grants change permission for a good reason must not silently open every
    field at the same time."""
    request = rf.get("/admin/")
    request.user = get_user_model()(username="x", role="manager", is_superuser=True)

    readonly = set(site_admin.get_readonly_fields(request))
    excluded = set(site_admin.get_exclude(request) or ())
    editable = {f.name for f in model._meta.fields} - readonly - excluded

    assert editable == set(), f"{model._meta.label} leaves {editable} editable"


@pytest.mark.parametrize("model,site_admin", _registered())
def test_every_admin_derives_from_the_read_only_base(model, site_admin):
    """The registry is the thing that decays. Naming the base class here means
    a plain `admin.site.register(Model)` in module 11 fails immediately rather
    than quietly shipping an editable form."""
    assert isinstance(site_admin, ReadOnlyAdmin)


# --------------------------------------------------------------------------
# The pages actually render
# --------------------------------------------------------------------------


@pytest.mark.parametrize("model,site_admin", _all_registered())
def test_every_changelist_loads(model, site_admin, staff_client):
    """This is where a typo in `list_display`, a bad `list_select_related`, or
    a field renamed out from under the admin surfaces — as a 500 on the page
    somebody opened because something else was already wrong."""
    response = staff_client.get(_url(model, "changelist"))

    assert response.status_code == 200


@pytest.mark.parametrize("model,site_admin", _registered())
def test_the_add_page_is_gone_for_every_model(model, site_admin, staff_client):
    """Refusing add permission must remove the route, not just the button. A
    reachable add form is a writable admin however the page is styled."""
    response = staff_client.get(_url(model, "add"))

    assert response.status_code == 403


def test_a_detail_page_renders_the_row_without_offering_to_change_it(staff_client, order):
    response = staff_client.get(_url(type(order), "change", order.pk))

    assert response.status_code == 200
    body = response.content.decode()
    assert order.customer_name in body
    # Django keeps the `submit-row` container in the template and empties it,
    # so its presence proves nothing. The buttons inside are what matter.
    assert 'name="_save"' not in body
    assert 'name="_delete"' not in body


def test_posting_to_a_detail_page_changes_nothing(staff_client, order):
    """The button being absent is presentation. This is the actual guard: a
    hand-made POST, which is what a curious manager with the URL would send."""
    before = order.customer_name

    response = staff_client.post(
        _url(type(order), "change", order.pk), {"customer_name": "შეცვლილი"}
    )
    order.refresh_from_db()

    assert response.status_code == 403
    assert order.customer_name == before


def test_posting_a_delete_changes_nothing(staff_client, order):
    response = staff_client.post(_url(type(order), "delete", order.pk), {"post": "yes"})
    order.refresh_from_db()

    assert response.status_code == 403
    assert order.is_deleted is False


# --------------------------------------------------------------------------
# The two rows that could break a page on their own
# --------------------------------------------------------------------------


def test_the_password_hash_is_not_on_screen(staff_client, oils_picker):
    """BR-86 keeps deactivated accounts forever, so these rows outlive the
    people in them. A read-only page cannot change a hash, but putting one on
    screen invites someone to paste it into a ticket."""
    response = staff_client.get(_url(type(oils_picker), "change", oils_picker.pk))

    assert response.status_code == 200
    assert oils_picker.password not in response.content.decode()


def test_a_flawed_item_with_a_photo_renders(staff_client, oils_picker, oil_article):
    """`MEDIA_URL` is None on purpose (doc 02 §5.8): BR-29 photos stream through
    a guarded view and are never served raw. Anything asking a photo field for
    its `.url` therefore raises — including an admin page trying to render a
    thumbnail. This proves the page survives a row that has one.
    """
    from django.core.files.uploadedfile import SimpleUploadedFile

    from apps.returns.models import FlawedItem, FlawedSource

    buffer = io.BytesIO()
    Image.new("RGB", (60, 40), (200, 30, 30)).save(buffer, format="JPEG")

    item = FlawedItem.objects.create(
        article=oil_article,
        item_name=oil_article.name,
        source=FlawedSource.CUSTOMER_RETURN,
        qty=1,
        reason="ბოთლი გატეხილია",
        photo=SimpleUploadedFile("IMG_4471.jpg", buffer.getvalue(), "image/jpeg"),
        reported_by=oils_picker,
    )

    assert staff_client.get(_url(FlawedItem, "changelist")).status_code == 200
    assert staff_client.get(_url(FlawedItem, "change", item.pk)).status_code == 200


def test_an_inbox_event_that_failed_shows_as_a_tick_not_a_stack_trace(staff_client):
    """1C errors arrive here as tracebacks. Rendered as text they push every
    other column off the changelist, which is the one page somebody opens
    precisely because a webhook failed."""
    from apps.integration.models import InboxEvent

    InboxEvent.objects.create(
        idempotency_key="evt-1", event_type="order.created", payload={}, error="Traceback..."
    )
    InboxEvent.objects.create(idempotency_key="evt-2", event_type="order.created", payload={})

    response = staff_client.get(_url(InboxEvent, "changelist"))

    assert response.status_code == 200
    body = response.content.decode()
    assert "Traceback..." not in body


# --------------------------------------------------------------------------
# Accounts, which do write — and write through `services.py`
#
# Every test below drives the real admin over HTTP, because what is being
# checked is not that `save_model` contains a call. It is that the rules the
# service carries actually took effect on the row the page produced: an admin
# that started writing to the ORM directly would render identically and fail
# every one of these.
# --------------------------------------------------------------------------


def _add_account(staff_client, **overrides):
    """POST the account add form. Defaults make a valid oils picker."""
    payload = {
        "username": "nino",
        "full_name": "ნინო ბ.",
        "password1": "warehouse-tbilisi-7",
        "role": "picker",
        "team": "oils",
    }
    payload.update(overrides)
    return staff_client.post(_url(get_user_model(), "add"), payload)


def test_the_account_add_page_is_reachable(staff_client):
    """The closed loop this exists to break: BR-67 has no self-registration, so
    on an empty database the manager app cannot be signed in to and therefore
    cannot create the manager that would let it be."""
    response = staff_client.get(_url(get_user_model(), "add"))

    assert response.status_code == 200


def test_creating_an_account_hashes_with_argon2_and_forces_a_change(staff_client):
    """Three properties of `create_account`, none of which a direct ORM write
    would have: the hasher from `PASSWORD_HASHERS`, `must_change_password`
    (a password two people know from the moment it exists), and an audit row."""
    from apps.common.models import AuditLog

    _add_account(staff_client)
    user = get_user_model().objects.get(username="nino")

    assert user.password.startswith("argon2")
    assert user.check_password("warehouse-tbilisi-7")
    assert user.must_change_password is True
    assert AuditLog.objects.filter(entity_type="user", entity_id=user.pk, action="created").exists()


def test_the_admin_refuses_a_picker_with_no_team(staff_client):
    """BR-14, and the check constraint would refuse the row anyway — as a
    500 page rather than as a message beside the field."""
    response = _add_account(staff_client, team="")

    assert response.status_code == 200  # the form came back, rather than redirecting
    assert get_user_model().objects.filter(username="nino").count() == 0


def test_the_admin_refuses_a_manager_carrying_a_team(staff_client):
    """The other half of BR-14."""
    _add_account(staff_client, username="lasha", role="manager", team="oils")

    assert get_user_model().objects.filter(username="lasha").count() == 0


def test_a_password_the_validators_reject_creates_no_account(staff_client):
    """`AUTH_PASSWORD_VALIDATORS` were decorative once already in this codebase
    — configured, and never called. Eight characters, all digits."""
    _add_account(staff_client, password1="12345678")

    assert get_user_model().objects.filter(username="nino").count() == 0


def test_deactivating_an_account_here_signs_the_phone_out(staff_client, oils_picker):
    """BR-86 through BR-54. A row flipped straight in the ORM would leave the
    token alive, and the phone in their pocket would go on answering as them."""
    from apps.accounts.authentication import issue_token
    from apps.accounts.models import DeviceToken

    issue_token(oils_picker)
    assert DeviceToken.objects.filter(user=oils_picker).exists()

    staff_client.post(
        _url(type(oils_picker), "change", oils_picker.pk),
        {"full_name": oils_picker.get_full_name(), "team": oils_picker.team, "is_active": ""},
    )
    oils_picker.refresh_from_db()

    assert oils_picker.is_active is False
    assert not DeviceToken.objects.filter(user=oils_picker).exists()


def test_an_account_cannot_be_deleted_through_the_admin(staff_client, oils_picker):
    """BR-86: accounts are closed, never deleted, so the audit trail can always
    resolve a name. Deleting one would orphan every entry pointing at it."""
    response = staff_client.post(_url(type(oils_picker), "delete", oils_picker.pk), {"post": "yes"})

    assert response.status_code == 403
    assert get_user_model().objects.filter(pk=oils_picker.pk).exists()


def test_the_temporary_password_action_revokes_and_forces_a_change(staff_client, oils_picker):
    """BR-95 from the admin, and it is the same service the manager screen
    calls — so it revokes both credentials, which is what distinguishes a reset
    from BR-85's self-service change."""
    from apps.accounts.authentication import issue_token
    from apps.accounts.models import DeviceToken

    issue_token(oils_picker)
    before = oils_picker.password

    staff_client.post(
        _url(type(oils_picker), "changelist"),
        {
            "action": "issue_temporary_password",
            "_selected_action": [str(oils_picker.pk)],
        },
    )
    oils_picker.refresh_from_db()

    assert oils_picker.password != before
    assert oils_picker.must_change_password is True
    assert not DeviceToken.objects.filter(user=oils_picker).exists()


def test_the_password_hash_is_not_on_the_account_change_page(staff_client, oils_picker):
    """The page writes now, and that makes this more load-bearing than it was,
    not less: BR-85 is self-service and BR-95 is the action above, so a hash on
    screen is neither of them and only ever ends up pasted into a ticket."""
    response = staff_client.get(_url(type(oils_picker), "change", oils_picker.pk))

    assert response.status_code == 200
    assert oils_picker.password not in response.content.decode()
