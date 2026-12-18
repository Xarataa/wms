"""Picker actions: claim, scan, report, return to shelf. Doc 04 §2, §3.

Thin by design: authorize, call one service, serialize. Every rejection code in
doc 04 §8 comes from the service raising `WmsError`.
"""

from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.serializers import MeResponseSerializer
from apps.common.etag import conditional
from apps.common.permissions import IsActiveAccount, IsClockedIn
from apps.picking import services
from apps.picking.serializers import (
    ActivitySerializer,
    ClaimResponseSerializer,
    DiscrepancyReportSerializer,
    InsufficientSerializer,
    ReleaseResponseSerializer,
    ReturnTaskListSerializer,
    ScanResponseSerializer,
    ScanSerializer,
    TaskCompletedSerializer,
    me_payload,
    return_task_row,
)


@extend_schema(responses=MeResponseSerializer)
class MeView(APIView):
    """GET /me — polled every 3 s, and the single source of truth for the lock banner.

    Doc 04 §1 groups this endpoint with auth, but its payload is mostly picking
    state — the held position and the picker KPI — so it is served from here.
    `accounts` cannot host it without importing `picking`, which would close the
    cycle accounts -> picking -> notifications -> accounts. The URL is unchanged.

    Note the permission: `IsActiveAccount`, not `IsClockedIn`. A picker who has
    not clocked in must still be able to read `/me`, because that is the
    response telling them so (BR-70).
    """

    permission_classes = [IsActiveAccount]

    def get(self, request):
        return conditional(request, me_payload(request.user))


@extend_schema(responses=ActivitySerializer)
@api_view(["GET"])
@permission_classes([IsActiveAccount])
def my_activity_view(request):
    """GET /me/activity — a picker's own months. BR-51.

    Not folded into `/me`, which is polled every three seconds by every phone in
    the building: this is a dozen months of history that changes at most once a
    day, and putting it there would re-send it 1,200 times a shift.
    """
    months = _months_asked_for(request)
    return conditional(request, {"months": services.monthly_activity(request.user, months)})


def _months_asked_for(request) -> int:
    """`?months=`, clamped. Shared by the picker's own view and the manager's.

    Clamped rather than validated: a client asking for a thousand months is not
    an error worth an error message, and an unbounded number here is a query
    somebody can make arbitrarily expensive from the address bar.
    """
    try:
        months = int(request.query_params.get("months", 12))
    except (TypeError, ValueError):
        months = 12
    return max(1, min(months, 36))


@extend_schema(request=None, responses=ClaimResponseSerializer)
@api_view(["POST"])
@permission_classes([IsClockedIn])
def claim_view(request, position_id: int):
    """POST /positions/:id/claim — BR-01, BR-02, BR-12, BR-13, BR-61."""
    position = services.claim_position(request.user, position_id)
    return Response(
        {
            "positionId": position.id,
            "status": position.status,
            "qtyRequired": position.qty_required,
            "qtyPicked": position.qty_picked,
        }
    )


@extend_schema(request=None, responses=ReleaseResponseSerializer)
@api_view(["POST"])
@permission_classes([IsClockedIn])
def release_view(request, position_id: int):
    """POST /positions/:id/release — BR-06: the picker may unlock their own."""
    position = services.release_position(request.user, position_id)
    return Response({"positionId": position.id, "status": position.status})


@extend_schema(request=ScanSerializer, responses=ScanResponseSerializer)
@api_view(["POST"])
@permission_classes([IsClockedIn])
def scan_view(request, position_id: int):
    """POST /positions/:id/scan — BR-03, BR-39, BR-40."""
    body = ScanSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    result = services.record_scan(
        request.user,
        position_id,
        body.validated_data["barcode"],
        body.validated_data["clientUuid"],
    )
    return Response(result)


@extend_schema(request=None, responses=DiscrepancyReportSerializer)
@api_view(["POST"])
@permission_classes([IsClockedIn])
def not_found_view(request, position_id: int):
    """POST /positions/:id/not-found — BR-15, BR-75."""
    return Response(services.report_not_found(request.user, position_id))


@extend_schema(request=InsufficientSerializer, responses=DiscrepancyReportSerializer)
@api_view(["POST"])
@permission_classes([IsClockedIn])
def insufficient_view(request, position_id: int):
    """POST /positions/:id/insufficient — BR-18, BR-75."""
    body = InsufficientSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    return Response(
        services.report_insufficient(request.user, position_id, body.validated_data["qtyFound"])
    )


@extend_schema(responses=ReturnTaskListSerializer)
class ReturnToShelfView(APIView):
    """GET /return-to-shelf — BR-49: open to any picker, so no team filter."""

    permission_classes = [IsClockedIn]

    def get(self, request):
        payload = {"tasks": [return_task_row(t) for t in services.open_return_tasks()]}
        return conditional(request, payload)


@extend_schema(request=None, responses=TaskCompletedSerializer)
@api_view(["POST"])
@permission_classes([IsClockedIn])
def complete_return_task_view(request, task_id: int):
    """POST /return-to-shelf/:id/complete — BR-19: no scan."""
    task = services.complete_return_task(request.user, task_id)
    return Response({"id": task.id, "status": task.status})
