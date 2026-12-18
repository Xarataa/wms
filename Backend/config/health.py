"""GET /health — doc 02 §11, doc 04 §9.

Health is an operations view of the whole system, not the concern of any one
app: it probes the database, the outbox depth, and the last contact with 1C.
It therefore lives at the composition root, which is the one place allowed to
know about every app, rather than in `common` — which must stay a leaf.
"""

import logging

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.common.models import HealthProbe
from apps.common.timeutils import iso, now
from apps.integration.models import OutboxEvent

logger = logging.getLogger(__name__)


class HealthSerializer(serializers.Serializer):
    """Doc 04 §9."""

    status = serializers.CharField()
    database = serializers.CharField()
    outboxDepth = serializers.IntegerField()
    oldestUndeliveredAt = serializers.CharField(allow_null=True)
    lastOneCContactAt = serializers.CharField(allow_null=True)


#: How often the probe actually writes. Doc 02 §11 asks for a write probe, not
#: for a write per request — and the distinction is load-bearing on SQLite.
#:
#: This endpoint is unauthenticated by design: doc 04 §9 specifies it, Caddy
#: does not restrict it, and `deploy/README.md` curls it. So anybody who can
#: reach the host could take the database's single exclusive write lock on every
#: request, which is the one resource doc 02 §3.1's whole concurrency argument
#: is built around — every claim and every scan queues behind it.
#:
#: Ten seconds keeps the probe meaningful (a read-only disk is caught within one
#: interval, and monitors poll at 10–30 s) while making a flood cost one indexed
#: read each.
PROBE_INTERVAL_SECONDS = 10


def _probe_database() -> bool:
    """Prove the disk still accepts writes, without writing every time.

    A read proves almost nothing on a WAL database: the failure worth catching
    is a full or read-only disk, and only a write finds it. So this writes — but
    at most once per `PROBE_INTERVAL_SECONDS`, and reports the standing result
    in between.

    The interval is held on the probe row rather than in memory, because doc 02
    §11 runs three gunicorn workers and a per-process timer would let each of
    them write on its own schedule. Two workers racing past the cutoff both
    write, which is harmless — one wins, and the point was that a write happened.
    """
    moment = now()
    try:
        probe = HealthProbe.objects.filter(singleton=1).first()
        if probe is not None and (moment - probe.at).total_seconds() < PROBE_INTERVAL_SECONDS:
            # A write inside the window already proved the disk accepts them.
            return True
        HealthProbe.objects.update_or_create(singleton=1, defaults={"at": moment})
        return True
    except Exception:  # noqa: BLE001
        logger.exception("health probe write failed")
        return False


@extend_schema(responses=HealthSerializer)
@api_view(["GET"])
@permission_classes([AllowAny])
def health_view(request):
    """Doc 02 §11, doc 04 §9: a database write probe, and the 1C boundary."""
    database_ok = _probe_database()

    undelivered = OutboxEvent.objects.filter(delivered_at__isnull=True)
    oldest = undelivered.order_by("created_at").values_list("created_at", flat=True).first()
    last_delivered = (
        OutboxEvent.objects.filter(delivered_at__isnull=False)
        .order_by("-delivered_at")
        .values_list("delivered_at", flat=True)
        .first()
    )

    payload = {
        "status": "ok" if database_ok else "degraded",
        "database": "ok" if database_ok else "error",
        "outboxDepth": undelivered.count(),
        "oldestUndeliveredAt": iso(oldest),
        # The last event 1C accepted is the only proof it is still answering.
        "lastOneCContactAt": iso(last_delivered),
    }
    return Response(payload, status=200 if database_ok else 503)
