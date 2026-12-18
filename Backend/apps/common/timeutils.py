"""Time rules. Doc 02 §5.2.

`USE_TZ = True` with `TIME_ZONE = "Asia/Tbilisi"`, so Django stores UTC and
renders Tbilisi time.

"Same day" for order grouping (BR-50) is the Tbilisi calendar day, computed once
at intake and stored on the order. Deriving it later from a UTC timestamp puts
an order placed at 02:00 Tbilisi into the previous day.
"""

from datetime import UTC, date, datetime, timedelta

from django.utils import timezone


def now() -> datetime:
    return timezone.now()


def business_date(moment: datetime | None = None) -> date:
    """The Tbilisi calendar day a moment belongs to (BR-50)."""
    moment = moment or now()
    if timezone.is_naive(moment):
        moment = timezone.make_aware(moment, timezone.get_default_timezone())
    return timezone.localtime(moment).date()


def business_day_bounds(day: date) -> tuple[datetime, datetime]:
    """The UTC half-open interval `[start, end)` covering one Tbilisi day.

    KPI counts (BR-51) and report ranges are asked for in Tbilisi days but query
    UTC columns, so the conversion happens here rather than in each caller.
    """
    tz = timezone.get_default_timezone()
    start = timezone.make_aware(datetime.combine(day, datetime.min.time()), tz)
    end = start + timedelta(days=1)
    return start, end


def iso(moment: datetime | None) -> str | None:
    """ISO-8601 UTC with a trailing `Z` — the wire format for every timestamp."""
    if moment is None:
        return None
    return (
        moment.astimezone(UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
