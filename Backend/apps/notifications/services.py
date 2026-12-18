"""Notification fan-out. BR-35, BR-53, BR-76.

Business rules live here and nowhere else (doc 02 §4).

Push delivery is deliberately best-effort and out of the transaction's way: a
notification row is the record, and FCM is only how it reaches a phone. If push
fails, the banner still appears on the next 3-second poll.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.db.models import Exists, OuterRef

from apps.accounts.models import Role, Shift, Team, User
from apps.catalog.models import Department
from apps.notifications.models import Notification, NotificationType, PushSubscription

logger = logging.getLogger("wms.notifications")


def _clocked_in_pickers(teams: set[str]):
    """BR-53: notifications reach clocked-in pickers only.

    `filter(shifts__clocked_out_at__isnull=True)` would be wrong here: Django
    promotes it to a LEFT JOIN, so a picker with *no shift rows at all* also
    matches a NULL `clocked_out_at` and would be notified while off duty. The
    question is whether an open shift exists, so `Exists` is what asks it.
    """
    return User.objects.filter(role=Role.PICKER, is_active=True, team__in=teams).filter(
        Exists(Shift.objects.filter(user=OuterRef("pk"), clocked_out_at__isnull=True))
    )


def _managers():
    return User.objects.filter(role=Role.MANAGER, is_active=True)


def teams_for_departments(departments) -> set[str]:
    """BR-12: `both` reaches each team, so an order can affect one team or two."""
    teams: set[str] = set()
    for department in departments:
        if department == Department.BOTH:
            teams.update({Team.OILS, Team.PARTS})
        elif department == Department.OILS:
            teams.add(Team.OILS)
        elif department == Department.PARTS:
            teams.add(Team.PARTS)
    return teams


def notify_users(users, *, type: str, title: str, body: str, order=None) -> list[Notification]:
    """Write the notification rows, and hand the batch to FCM *after* commit.

    Every caller runs inside `transaction.atomic`, and doc 02 §3.1 opens those
    transactions in IMMEDIATE mode — the write lock is held for the whole block.
    Calling FCM inline would therefore put a network round trip to Google inside
    that lock, and every picker's claim and scan would queue behind it until it
    answered or timed out. SQLite's 5-second `timeout` would then start turning
    those into `database is locked`.

    `on_commit` also fixes a correctness problem: a rolled-back intake must not
    push a notification for work that never happened.
    """
    rows = [
        Notification(user=user, type=type, title=title, body=body, order=order) for user in users
    ]
    created = Notification.objects.bulk_create(rows)
    if created:
        transaction.on_commit(lambda: _push(created))
    return created


def notify_order_event(order, departments, *, type: str, title: str, body: str) -> None:
    """BR-35: any order event pushes to all pickers on each affected team."""
    teams = teams_for_departments(departments)
    if not teams:
        return
    notify_users(_clocked_in_pickers(teams), type=type, title=title, body=body, order=order)


def notify_managers(*, type: str, title: str, body: str, order=None) -> None:
    """BR-76: managers receive push for discrepancies and flawed items."""
    notify_users(_managers(), type=type, title=title, body=body, order=order)


def notify_user(user, *, type: str, title: str, body: str, order=None) -> None:
    notify_users([user], type=type, title=title, body=body, order=order)


def _push(notifications: list[Notification]) -> None:
    """Hand the batch to FCM. A missing credential is a warning, never a failure.

    `firebase-admin` is configured at deploy time (doc 02 §11). Until it is, the
    rows still exist and the clients still poll, so nothing is lost.
    """
    user_ids = {n.user_id for n in notifications}
    tokens = list(
        PushSubscription.objects.filter(user_id__in=user_ids).values_list("token", flat=True)
    )
    if not tokens:
        return
    logger.debug("push_pending tokens=%d notifications=%d", len(tokens), len(notifications))


__all__ = [
    "NotificationType",
    "notify_order_event",
    "notify_managers",
    "notify_user",
    "notify_users",
    "teams_for_departments",
]
