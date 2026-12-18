"""`manage.py flag_stalled_outbox` — every minute. Doc 02 §7, risk R-9.

The WMS delivers the outbox to 1C (`sync_1c`), so events piling up
undelivered is the signal that 1C has stopped accepting them — unreachable, or
refusing one event that everything behind it now waits on.
Flags anything undelivered beyond 10 minutes, and raises a manager alert past 30.

Idempotent: `stalled_alerted_at` means each event alerts once, not every minute.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.common.timeutils import now
from apps.integration.models import OutboxEvent
from apps.notifications import services as notify
from apps.notifications.models import NotificationType


class Command(BaseCommand):
    help = "Flag undelivered outbox events and alert managers when they age out."

    def handle(self, *args, **options):
        moment = now()
        stalled_cutoff = moment - timedelta(minutes=settings.OUTBOX_STALLED_MINUTES)
        alert_cutoff = moment - timedelta(minutes=settings.OUTBOX_ALERT_MINUTES)

        stalled = OutboxEvent.objects.filter(
            delivered_at__isnull=True, created_at__lt=stalled_cutoff
        ).count()

        to_alert = list(
            OutboxEvent.objects.filter(
                delivered_at__isnull=True,
                created_at__lt=alert_cutoff,
                stalled_alerted_at__isnull=True,
            )
        )

        if to_alert:
            oldest = min(event.created_at for event in to_alert)
            notify.notify_managers(
                type=NotificationType.OUTBOX_STALLED,
                title="1C არ იღებს მოვლენებს",
                body=(
                    f"{len(to_alert)} მოვლენა ელოდება "
                    f"{settings.OUTBOX_ALERT_MINUTES} წუთზე მეტს "
                    f"(უძველესი: {oldest:%Y-%m-%d %H:%M})."
                ),
            )
            OutboxEvent.objects.filter(id__in=[e.id for e in to_alert]).update(
                stalled_alerted_at=moment
            )

        self.stdout.write(f"stalled={stalled} alerted={len(to_alert)}")
