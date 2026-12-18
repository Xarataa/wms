"""The notification feed and push registration over HTTP. Doc 04 §5, §6.

The fan-out rules (BR-35, BR-53, BR-76) are covered in `test_notification_rules`;
this covers the endpoints the apps actually call. The feed is polled, so its
conditional-request behaviour matters as much as its contents: doc 02 §3.3 chose
polling on the basis that an unchanged answer costs almost nothing.
"""

import pytest

from apps.notifications.models import Notification, NotificationType, PushSubscription

pytestmark = pytest.mark.django_db


def sign_in(api, username="gio", password="picker-pass-1"):
    return api.post(
        "/api/auth/login", {"username": username, "password": password}, format="json"
    )


def notify(user, *, title="ახალი შეკვეთა", read=False):
    row = Notification.objects.create(
        user=user,
        type=NotificationType.ORDER_NEW,
        title=title,
        body="შეკვეთა 81300",
    )
    if read:
        from apps.common.timeutils import now

        Notification.objects.filter(pk=row.pk).update(read_at=now())
    return row


# --------------------------------------------------------------------------
# The feed
# --------------------------------------------------------------------------


def test_the_feed_returns_this_persons_notifications(api, oils_picker):
    sign_in(api)
    first = notify(oils_picker, title="ერთი")
    second = notify(oils_picker, title="ორი")

    response = api.get("/api/notifications")

    assert response.status_code == 200
    body = response.json()
    # Newest first: the banner shows the most recent thing that happened.
    assert [n["id"] for n in body["notifications"]] == [second.pk, first.pk]
    assert body["unread"] == 2


def test_the_feed_never_shows_another_persons_notifications(
    api, oils_picker, second_oils_picker
):
    """Both are oils pickers on the same team, so the fan-out reaches both — but
    each person's banner is their own."""
    notify(second_oils_picker, title="სხვისი")
    mine = notify(oils_picker, title="ჩემი")
    sign_in(api)

    body = api.get("/api/notifications").json()

    assert [n["id"] for n in body["notifications"]] == [mine.pk]
    assert body["unread"] == 1


def test_the_unread_count_ignores_what_has_been_read(api, oils_picker):
    notify(oils_picker, read=True)
    notify(oils_picker)
    sign_in(api)

    body = api.get("/api/notifications").json()

    assert len(body["notifications"]) == 2
    assert body["unread"] == 1


def test_marking_everything_read_clears_the_count(api, oils_picker):
    notify(oils_picker)
    notify(oils_picker)
    sign_in(api)

    response = api.post("/api/notifications")

    assert response.status_code == 204
    body = api.get("/api/notifications").json()
    assert body["unread"] == 0
    # The notifications themselves stay; only the badge clears.
    assert len(body["notifications"]) == 2
    assert all(n["readAt"] for n in body["notifications"])


def test_the_feed_is_capped_so_a_long_history_cannot_bloat_the_poll(api, oils_picker):
    """It is fetched every few seconds; the banner only ever shows the top."""
    for index in range(55):
        notify(oils_picker, title=f"n{index}")
    sign_in(api)

    body = api.get("/api/notifications").json()

    assert len(body["notifications"]) == 50
    assert body["unread"] == 55, "the count is of everything, not of the page"


def test_the_feed_answers_304_when_nothing_changed(api, oils_picker):
    """Doc 04 §6: the steady state of a polled endpoint must cost almost
    nothing, which is what makes polling cheaper than a live connection."""
    notify(oils_picker)
    sign_in(api)

    first = api.get("/api/notifications")
    assert first.status_code == 200
    tag = first["ETag"]

    unchanged = api.get("/api/notifications", HTTP_IF_NONE_MATCH=tag)
    assert unchanged.status_code == 304

    notify(oils_picker, title="ახალი")
    changed = api.get("/api/notifications", HTTP_IF_NONE_MATCH=tag)
    assert changed.status_code == 200
    assert changed["ETag"] != tag


def test_the_feed_needs_a_signed_in_account(api, oils_picker):
    assert api.get("/api/notifications").status_code == 401


def test_a_manager_has_their_own_feed(api, manager):
    """BR-76: discrepancies and flawed items reach managers, not pickers."""
    notify(manager, title="შეუსაბამობა")
    sign_in(api, "nino", "manager-pass-1")

    body = api.get("/api/notifications").json()

    assert body["unread"] == 1


# --------------------------------------------------------------------------
# Push registration — BR-35
# --------------------------------------------------------------------------


def test_a_device_registers_its_push_token(api, oils_picker):
    sign_in(api)

    response = api.post(
        "/api/push/subscribe",
        {"token": "fcm-token-phone", "userAgent": "Android"},
        format="json",
    )

    assert response.status_code == 204
    subscription = PushSubscription.objects.get(token="fcm-token-phone")
    assert subscription.user_id == oils_picker.pk
    assert subscription.user_agent == "Android"
    assert subscription.last_seen_at is not None


def test_registering_the_same_token_twice_does_not_duplicate_it(api, oils_picker):
    """The app registers on every launch, so this happens constantly."""
    sign_in(api)

    api.post("/api/push/subscribe", {"token": "fcm-token-phone"}, format="json")
    api.post("/api/push/subscribe", {"token": "fcm-token-phone"}, format="json")

    assert PushSubscription.objects.filter(token="fcm-token-phone").count() == 1


def test_one_person_can_register_two_devices(api, oils_picker):
    """The subscription is keyed by token rather than by user precisely so a
    picker can have the phone and the desktop installed at once."""
    sign_in(api)

    api.post("/api/push/subscribe", {"token": "phone"}, format="json")
    api.post("/api/push/subscribe", {"token": "desktop"}, format="json")

    assert PushSubscription.objects.filter(user=oils_picker).count() == 2


def test_a_token_moves_with_the_device_when_someone_else_signs_in(
    api, oils_picker, second_oils_picker
):
    """A shared warehouse phone: the token stays, the owner changes.

    Leaving it attached to the previous person would push one picker's alerts
    to a handset now in somebody else's pocket.
    """
    sign_in(api)
    api.post("/api/push/subscribe", {"token": "shared-handset"}, format="json")
    api.post("/api/auth/logout")

    sign_in(api, "levan", "picker-pass-2")
    api.post("/api/push/subscribe", {"token": "shared-handset"}, format="json")

    subscription = PushSubscription.objects.get(token="shared-handset")
    assert subscription.user_id == second_oils_picker.pk
    assert PushSubscription.objects.count() == 1


def test_registering_a_push_token_needs_a_signed_in_account(api, oils_picker):
    assert api.post("/api/push/subscribe", {"token": "x"}, format="json").status_code == 401


def test_a_push_registration_without_a_token_is_rejected(api, oils_picker):
    sign_in(api)

    response = api.post("/api/push/subscribe", {}, format="json")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


# --------------------------------------------------------------------------
# Push delivery must stay outside the write lock
# --------------------------------------------------------------------------


def test_push_is_handed_over_only_after_the_transaction_commits(
    oil_article, oils_picker, monkeypatch, django_capture_on_commit_callbacks
):
    """Doc 02 §3.1 opens transactions in IMMEDIATE mode, so the write lock is
    held for the whole block.

    Calling FCM inline would put a network round trip to Google inside that
    lock, and every picker's claim and scan would queue behind it — SQLite's
    5-second timeout turning the wait into `database is locked`. The rows are
    written in the transaction; the delivery is deferred past the commit.
    """
    from apps.accounts.services import clock_in
    from apps.notifications import services as notify_services
    from apps.orders.services import apply_order_payload
    from tests.conftest import line, onec_order

    clock_in(oils_picker)
    delivered: list[list] = []
    monkeypatch.setattr(notify_services, "_push", lambda batch: delivered.append(batch))

    with django_capture_on_commit_callbacks(execute=True):
        apply_order_payload(onec_order(lines=[line(oil_article.article, oil_article.name, 2)]))

        # Inside the transaction the row exists, but nothing has gone to FCM.
        assert Notification.objects.filter(user=oils_picker).count() == 1
        assert delivered == [], "FCM must not be called while the write lock is held"

    # Only once the block commits does the batch go out.
    assert len(delivered) == 1
    assert delivered[0][0].user_id == oils_picker.pk


def test_a_rolled_back_change_pushes_nothing(oil_article, oils_picker, monkeypatch):
    """A notification for work that never happened is worse than none: the
    picker walks to a shelf for an order that was never accepted."""
    from django.db import transaction

    from apps.accounts.services import clock_in
    from apps.notifications import services as notify_services

    clock_in(oils_picker)
    delivered: list[list] = []
    monkeypatch.setattr(notify_services, "_push", lambda batch: delivered.append(batch))

    with pytest.raises(RuntimeError):
        with transaction.atomic():
            notify_services.notify_user(
                oils_picker, type=NotificationType.ORDER_NEW, title="t", body="b"
            )
            raise RuntimeError("intake failed after the notification was written")

    assert Notification.objects.filter(user=oils_picker).count() == 0
    assert delivered == [], "a rolled-back notification must never be delivered"


def test_push_delivery_is_a_no_op_when_nobody_has_registered_a_device(oils_picker, caplog):
    """FCM is wired in at deploy time (doc 02 §11).

    Until it is — and for any picker who has not installed the app — the rows
    still exist and the client still polls every 3 seconds, so nothing is lost
    by there being nowhere to push to.
    """
    from apps.notifications import services as notify_services

    row = notify(oils_picker)

    notify_services._push([row])  # must not raise

    assert Notification.objects.filter(pk=row.pk).exists()


def test_push_delivery_targets_only_the_devices_of_the_notified_people(
    oils_picker, second_oils_picker, caplog
):
    """A notification for one picker must not be handed to another picker's
    handset, even though both are on the same team."""
    import logging

    from apps.notifications import services as notify_services

    PushSubscription.objects.create(user=oils_picker, token="mine")
    PushSubscription.objects.create(user=second_oils_picker, token="theirs")
    row = notify(oils_picker)

    with caplog.at_level(logging.DEBUG, logger="wms.notifications"):
        notify_services._push([row])

    assert "tokens=1" in caplog.text, "only the notified picker's device should be targeted"
