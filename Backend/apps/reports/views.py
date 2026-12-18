"""Manager screens: dashboard, pickers, orders, issue queues, reports.

Doc 04 §5. Every route here is manager-only, which is also what carries BR-33 —
this is the only place money leaves the server.
"""

import io
from datetime import date, timedelta

from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiTypes, extend_schema, extend_schema_view
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import services as account_services
from apps.accounts.models import Role, Shift, User
from apps.accounts.serializers import (
    CreatePickerSerializer,
    TemporaryPasswordSerializer,
    UpdatePickerSerializer,
    account_detail,
)
from apps.catalog.models import Article, Barcode
from apps.common.errors import WmsError
from apps.common.etag import conditional
from apps.common.permissions import IsManager
from apps.common.timeutils import business_date, business_day_bounds, iso
from apps.integration import services as integration_services
from apps.integration.models import OutboxEvent
from apps.orders import services as order_services
from apps.orders.models import Order, OrderStatus, Position, PositionStatus
from apps.orders.serializers import OrderDetailSerializer
from apps.picking import services as picking_services
from apps.picking.models import Discrepancy, DiscrepancyStatus, DiscrepancyType
from apps.picking.serializers import (
    ActivitySerializer,
    DiscrepancyListSerializer,
    DiscrepancySerializer,
    ForwardSerializer,
    discrepancy_row,
)
# Hoisted from inside `picker_activity_view`, where it had been a function-local
# import. Doc 06 §11 allows that only where a cycle genuinely requires it, and
# warns that a workaround left in place becomes a rule — which is what this had
# become: three other `apps.picking` modules are imported here at module scope
# and nobody could say why the fourth was different. Checked rather than
# assumed: `apps/picking/views.py` imports nothing from `apps.reports`, in
# either direction. There was no cycle.
from apps.picking.views import _months_asked_for
from apps.reports import services as report_services
from apps.reports.serializers import (
    AssignResponseSerializer,
    AssignSerializer,
    DashboardSerializer,
    ForceReleaseResponseSerializer,
    ManagerOrderListSerializer,
    ManualCompleteRequestSerializer,
    ManualCompleteResponseSerializer,
    PickerDetailSerializer,
    PickerUpdatedSerializer,
    PickerListSerializer,
    PriorityResponseSerializer,
    PrioritySerializer,
    ReportSerializer,
)
from apps.returns.models import FlawedItem, FlawedStatus

# Doc 05 §3.3's "needs attention". One release is a wrong tap on a phone held
# one-handed; two is coincidence; three is the warehouse saying something about
# that item. Named rather than typed inline so the number can be argued about in
# one place once the warehouse has opinions about it.
REPEATED_DROP_THRESHOLD = 3

# How many rows one manager list returns.
#
# Both lists that use it are sorted newest-first and searched server-side, so a
# manager looking for something specific still finds it. What the cap must never
# do is present its own edge as the end of the record — so every response
# carries the unpaged `total` beside the page, and the screen says "300 of
# 4,182". The catalogue list has done this since it was written (`PAGE_LIMIT` in
# `catalog.views`); these two silently truncated instead, and the issue list is
# a work queue, so the rows past the cap were open problems nobody was shown.
PAGE_LIMIT = 300


# --------------------------------------------------------------------------
# Dashboard — doc 04 §5.1
# --------------------------------------------------------------------------


@extend_schema(responses=DashboardSerializer)
class DashboardView(APIView):
    """GET /manager/dashboard — polled every 3 s.

    Answers the four questions a manager actually asks: who is on shift, what
    are they holding, what is waiting, and is 1C still listening.
    """

    permission_classes = [IsManager]

    def get(self, request):
        # `shifts__clocked_out_at__isnull=True` would LEFT JOIN and match every
        # picker who has never clocked in at all, so ask for an open shift.
        open_shift = Exists(Shift.objects.filter(user=OuterRef("pk"), clocked_out_at__isnull=True))
        on_shift = (
            User.objects.filter(role=Role.PICKER, is_active=True)
            .filter(open_shift)
            .annotate(has_open_shift=open_shift)
        )

        # This endpoint is polled every 3 seconds (doc 02 §3.3), so the KPI is
        # resolved for the whole team at once rather than three COUNT queries
        # per picker, and the held positions in one pass rather than one each.
        on_shift = list(on_shift)
        batched = picking_services.picker_stats_for(on_shift)
        holdings = picking_services.held_positions_for(on_shift)

        pickers = [
            {
                **account_detail(picker, batched.get(picker.pk, {})),
                "holding": holdings.get(picker.pk),
            }
            for picker in on_shift
        ]

        # BR-50's Tbilisi warehouse day, asked for the way the rest of the
        # codebase asks. These two counts used `completed_at__date` and
        # `manually_completed_at__date`, which resolve correctly but are a second
        # answer to a question `business_day_bounds` already answers everywhere
        # else — and a `__date` lookup wraps the column in a conversion, so no
        # index can serve it on an endpoint polled every three seconds.
        day_start, day_end = business_day_bounds(business_date())

        active = Order.objects.filter(is_deleted=False, status=OrderStatus.ACTIVE)
        open_issues = Discrepancy.objects.filter(status=DiscrepancyStatus.OPEN)
        undelivered = OutboxEvent.objects.filter(delivered_at__isnull=True)
        oldest = undelivered.order_by("created_at").values_list("created_at", flat=True).first()

        payload = {
            "pickers": pickers,
            "orders": {
                "active": active.count(),
                "completedToday": Order.objects.filter(
                    status=OrderStatus.COMPLETED,
                    is_deleted=False,
                    completed_at__gte=day_start,
                    completed_at__lt=day_end,
                ).count(),
                "unassigned": active.filter(assigned_to__isnull=True).count(),
            },
            "issues": {
                "open": open_issues.count(),
                "forwarded": Discrepancy.objects.filter(
                    status=DiscrepancyStatus.FORWARDED
                ).count(),
                # Doc 05 §3.2's sidebar badges. Split because they are two
                # separate pages (§3.5) and one number would not say which to
                # open.
                "openNotFound": open_issues.filter(type=DiscrepancyType.NOT_FOUND).count(),
                "openInsufficient": open_issues.filter(
                    type=DiscrepancyType.INSUFFICIENT_QTY
                ).count(),
            },
            # Doc 05 §3.3's "needs attention". Fixed queries only — the
            # dashboard is polled every 3 seconds, so nothing here may scale
            # with the size of the catalogue.
            "attention": {
                # BR-56: a flawed item sits here until a manager writes it off.
                "flawedAwaitingWriteOff": FlawedItem.objects.filter(
                    status=FlawedStatus.RECORDED
                ).count(),
                # Risk R-10: an article with no barcode blocks a position the
                # instant one is ordered (BR-61), and the picker cannot proceed.
                # The same shape as the list this number sits above — a count
                # and the rows beneath it disagreeing is a defect this screen
                # has already been caught by twice.
                "articlesWithoutBarcode": Article.objects.filter(
                    is_discontinued=False, replaced_by__isnull=True
                )
                .exclude(Exists(Barcode.objects.filter(article=OuterRef("pk"))))
                .exclude(replaces__barcodes__isnull=False)
                .count(),
                # BR-36: every new article defaults to `parts`. Until somebody
                # confirms it, a new oil is sitting in the wrong queue.
                "articlesUnreviewed": Article.objects.filter(
                    department_reviewed=False, is_discontinued=False, replaced_by__isnull=True
                ).count(),
                # BR-88: positions closed on a manager's authority instead of by
                # scanning, today. Counted over the Tbilisi warehouse day
                # (BR-50), like everything else a manager compares against a
                # shift.
                "manuallyCompletedToday": Position.objects.filter(
                    manually_completed_at__gte=day_start,
                    manually_completed_at__lt=day_end,
                ).count(),
                # BR-06: still open, and dropped enough times to be a pattern
                # rather than a mistap. One release is a wrong tap on a phone
                # held one-handed; two is coincidence; three is the warehouse
                # telling you something about that item.
                "positionsRepeatedlyDropped": Position.objects.filter(
                    release_count__gte=REPEATED_DROP_THRESHOLD,
                    order__is_deleted=False,
                )
                .exclude(status=PositionStatus.COMPLETED)
                .count(),
            },
            # risk R-9: an outbox that stops draining is the only sign that 1C has
            # stopped accepting events, since nothing polls inbound.
            "outbox": {
                "pending": undelivered.count(),
                "oldestPendingAt": iso(oldest),
            },
        }
        return conditional(request, payload)


# --------------------------------------------------------------------------
# Pickers — doc 04 §5.1, BR-34, BR-51, BR-67, BR-86
# --------------------------------------------------------------------------


@extend_schema(request=None, responses=TemporaryPasswordSerializer)
@api_view(["POST"])
@permission_classes([IsManager])
def reset_password_view(request, user_id: int):
    """POST /manager/pickers/:id/reset-password — BR-95.

    **The reply carries a live password, so it is a POST and it is never
    logged.** The request body is empty: there is nothing for a manager to
    choose here, and letting them type the temporary password would put a
    guessable one on a phone that stays signed in for months.

    Any manager can reset any account but their own, including the other
    manager's — which is the whole point, since the client has two and no other way
    back in. `409 CANNOT_RESET_SELF` explains the exception; BR-85's
    self-service change is what a signed-in person uses.
    """
    user = get_object_or_404(User, pk=user_id)
    password = account_services.reset_password(user, actor=request.user)
    return Response({"password": password})


@extend_schema_view(
    # One operationId per verb: naming the class would give GET and POST the
    # same id, and drf-spectacular would fall back to numeral suffixes that mean
    # nothing in the generated TypeScript.
    get=extend_schema(operation_id="manager_pickers_list", responses=PickerListSerializer),
    post=extend_schema(
        operation_id="manager_pickers_create",
        request=CreatePickerSerializer,
        responses=PickerDetailSerializer,
    ),
)
class PickerListView(APIView):
    """GET/POST /manager/pickers. `DELETE` is deliberately absent (BR-86)."""

    permission_classes = [IsManager]

    def get(self, request):
        people = list(
            User.objects.annotate(
                has_open_shift=Exists(
                    Shift.objects.filter(user=OuterRef("pk"), clocked_out_at__isnull=True)
                )
            ).order_by("role", "username")
        )
        # One grouped query per KPI window instead of three per picker.
        batched = picking_services.picker_stats_for([p for p in people if p.is_picker])
        payload = {
            "pickers": [
                account_detail(p, batched.get(p.pk, {}) if p.is_picker else {})
                for p in people
            ]
        }
        return conditional(request, payload)

    def post(self, request):
        body = CreatePickerSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        user = account_services.create_account(
            username=body.validated_data["username"],
            password=body.validated_data["password"],
            full_name=body.validated_data["fullName"],
            role=body.validated_data["role"],
            team=body.validated_data.get("team"),
            actor=request.user,
        )
        return Response(account_detail(user), status=201)


@extend_schema_view(
    get=extend_schema(operation_id="manager_pickers_detail", responses=PickerDetailSerializer),
    patch=extend_schema(
        operation_id="manager_pickers_update",
        request=UpdatePickerSerializer,
        # Not `PickerDetailSerializer`: that describes the GET, and promises
        # shifts, recent positions and timing this response has never sent.
        responses=PickerUpdatedSerializer,
    ),
)
class PickerDetailView(APIView):
    permission_classes = [IsManager]

    def get(self, request, user_id: int):
        user = get_object_or_404(User, pk=user_id)
        shifts = user.shifts.order_by("-clocked_in_at")[:20]
        recent = (
            Position.objects.filter(scans__user=user, status=PositionStatus.COMPLETED)
            .distinct()
            .order_by("-completed_at")[:20]
        )
        raised = (
            Discrepancy.objects.filter(reported_by=user)
            .select_related("order", "position")
            .order_by("-reported_at")[:20]
        )
        return Response(
            {
                **account_detail(user, picking_services.picker_stats(user)),
                "shifts": [
                    {
                        "id": s.id,
                        "clockedInAt": iso(s.clocked_in_at),
                        "clockedOutAt": iso(s.clocked_out_at),
                    }
                    for s in shifts
                ],
                "recentPositions": [
                    {
                        "id": p.id,
                        "orderNumber": p.order.doc_number,
                        "itemName": p.line_name,
                        "qty": p.qty_picked,
                        "completedAt": iso(p.completed_at),
                    }
                    for p in recent
                ],
                "discrepancies": [
                    {
                        "id": d.id,
                        "type": d.type,
                        "status": d.status,
                        "orderNumber": d.order.doc_number,
                        "itemName": d.position.line_name,
                        "qtyRequired": d.qty_required,
                        "qtyFound": d.qty_found,
                        "reportedAt": iso(d.reported_at),
                    }
                    for d in raised
                ],
                "discrepancyStats": picking_services.picker_discrepancy_stats(user),
                "timing": picking_services.picker_timing(user),
            }
        )

    def patch(self, request, user_id: int):
        """Rename, change team, or deactivate. Never delete (BR-86)."""
        user = get_object_or_404(User, pk=user_id)
        body = UpdatePickerSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        updated = account_services.update_account(
            user,
            full_name=body.validated_data.get("fullName"),
            team=body.validated_data.get("team"),
            is_active=body.validated_data.get("isActive"),
            actor=request.user,
        )
        payload = account_detail(updated)
        # Deactivating hands back whatever the person was holding (BR-86). The
        # units may be on a trolley belonging to somebody who has just gone
        # home, so the manager is told which item went back rather than being
        # left to notice it reappear in the queue.
        released = getattr(updated, "released_position", None)
        payload["releasedPosition"] = released.summary() if released else None
        return Response(payload)


# --------------------------------------------------------------------------
# Orders — doc 04 §5.2
# --------------------------------------------------------------------------


@extend_schema(responses=ManagerOrderListSerializer)
class ManagerOrderListView(APIView):
    permission_classes = [IsManager]

    def get(self, request):
        from apps.orders.serializers import manager_order_row

        # Annotated, not counted per row: this list returns up to 300 orders and
        # two queries per row would be 600. `distinct=True` because two
        # aggregates over the same join multiply each other otherwise.
        orders = (
            Order.objects.select_related("assigned_to")
            .annotate(
                positions_total=Count("positions", distinct=True),
                positions_done=Count(
                    "positions",
                    filter=Q(positions__status=PositionStatus.COMPLETED),
                    distinct=True,
                ),
            )
            .order_by("-received_at")
        )
        status = request.query_params.get("status")
        if status:
            orders = orders.filter(status=status)
        if request.query_params.get("includeDeleted") != "true":
            orders = orders.filter(is_deleted=False)
        query = request.query_params.get("q", "").strip()
        if query:
            orders = orders.filter(
                Q(doc_number__icontains=query) | Q(customer_name__icontains=query)
            )
        # One count, then one page — the count is what stops the cap reading as
        # the whole record.
        total = orders.count()
        page = list(orders[:PAGE_LIMIT])
        # One query for the whole page, not one per row (doc 02 §3.3).
        groups = order_services.group_order_numbers_map(page)
        departments = order_services.departments_map(page)
        payload = {
            "total": total,
            "orders": [
                manager_order_row(
                    o,
                    group_numbers=groups.get(o.id, []),
                    departments=departments.get(o.id, []),
                )
                for o in page
            ]
        }
        return conditional(request, payload)


@extend_schema_view(
    get=extend_schema(operation_id="manager_orders_detail", responses=OrderDetailSerializer)
)
class ManagerOrderDetailView(APIView):
    """GET /manager/orders/:id — one order and its positions. Doc 05 §3.4.

    Doc 04 §5.2 never listed this, and the gap only showed once the screen was
    built: a manager can force-release a position (`/manager/positions/:id/
    force-release`) but had no way to *see* a position id. The dashboard carries
    the one a picker is holding right now; nothing else did.

    Not the picker's `/orders/:id`, which is guarded by `IsClockedIn` and can
    never answer a manager. Relaxing that guard would have muddied doc 04 §2's
    picker endpoints for the sake of one manager screen.

    Two differences from the picker's view, both deliberate:

    * **`read_only=True`.** A manager never claims a position, so nothing is
      marked claimable — the server decides that rather than trusting the client
      to hide a button (BR-55's reasoning, applied here).
    * **Deleted orders are included.** 1C cancels explicitly (BR-63) and the
      manager's list shows cancelled orders struck through, so expanding one has
      to work. The picker's view filters them out.
    """

    permission_classes = [IsManager]

    def get(self, request, order_id: int):
        from apps.orders.serializers import order_detail

        order = get_object_or_404(Order, pk=order_id)
        return conditional(request, order_detail(order, user=request.user, read_only=True))


@extend_schema(responses=ActivitySerializer)
@api_view(["GET"])
@permission_classes([IsManager])
def picker_activity_view(request, user_id: int):
    """GET /manager/pickers/:id/activity — somebody else's months. BR-51.

    The same figures a picker sees in their own profile, deliberately: a manager
    and a picker looking at the same month must see the same number, or the
    conversation about it starts with an argument about the number.
    """
    picker = get_object_or_404(User, pk=user_id)
    months = _months_asked_for(request)
    return conditional(
        request, {"months": picking_services.monthly_activity(picker, months)}
    )


@extend_schema(request=AssignSerializer, responses=AssignResponseSerializer)
@api_view(["POST"])
@permission_classes([IsManager])
def assign_order_view(request, order_id: int):
    """POST /manager/orders/:id/assign — BR-74, `userId: null` unassigns."""
    body = AssignSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    order = get_object_or_404(Order, pk=order_id)
    user_id = body.validated_data["userId"]
    assignee = get_object_or_404(User, pk=user_id) if user_id else None
    order_services.assign_order(order, assignee, actor=request.user)
    return Response({"id": order.id, "assignedToId": order.assigned_to_id})


@extend_schema(request=PrioritySerializer, responses=PriorityResponseSerializer)
@api_view(["POST"])
@permission_classes([IsManager])
def set_priority_view(request, order_id: int):
    """POST /manager/orders/:id/priority — BR-08."""
    body = PrioritySerializer(data=request.data)
    body.is_valid(raise_exception=True)
    order = get_object_or_404(Order, pk=order_id)
    order_services.set_priority(order, body.validated_data["priority"], actor=request.user)
    return Response({"id": order.id, "priority": order.priority})


@extend_schema(request=None, responses=ForceReleaseResponseSerializer)
@api_view(["POST"])
@permission_classes([IsManager])
def force_release_view(request, position_id: int):
    """POST /manager/positions/:id/force-release — BR-06. Voids nothing."""
    position = picking_services.force_release(position_id, actor=request.user)
    return Response({"positionId": position.id, "status": position.status})


@extend_schema(
    request=ManualCompleteRequestSerializer, responses=ManualCompleteResponseSerializer
)
@api_view(["POST"])
@permission_classes([IsManager])
def manual_complete_view(request, position_id: int):
    """POST /manager/positions/:id/complete — BR-88.

    For the one case the picker's own app cannot answer: the units are at the
    shelf and the barcode will not read. "Not found" and "short" are both
    reportable without scanning, so neither is this.

    No quantity is accepted from anybody. The position closes at the quantity
    the order required, which is what keeps BR-03's promise intact — a manager
    authorises, they do not count.
    """
    body = ManualCompleteRequestSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    position = picking_services.manual_complete(
        position_id, body.validated_data["comment"], actor=request.user
    )
    return Response(
        {
            "positionId": position.id,
            "status": position.status,
            "qtyPicked": position.qty_picked,
            "qtyRequired": position.qty_required,
            "manuallyCompletedBy": position.manually_completed_by.full_name,
            "manuallyCompletedAt": iso(position.manually_completed_at),
        }
    )


# --------------------------------------------------------------------------
# Issue queues — doc 04 §5.3, BR-16, BR-17
# --------------------------------------------------------------------------


@extend_schema(responses=DiscrepancyListSerializer)
class IssueListView(APIView):
    """GET /manager/issues?type=&status= — two separate pages, polled every 10 s."""

    permission_classes = [IsManager]

    def get(self, request):
        # `position__article` because the row sends the brand and the article
        # separately (BR-90) and the article is a second table. Without it this
        # is one query per row — which `test_the_issue_queue_does_not_scale`
        # caught within a minute of the field being added.
        issues = Discrepancy.objects.select_related(
            "order", "position", "position__article", "reported_by"
        ).order_by("-reported_at")
        type_ = request.query_params.get("type")
        if type_:
            issues = issues.filter(type=type_)
        status = request.query_params.get("status")
        if status:
            issues = issues.filter(status=status)
        total = issues.count()
        page = list(issues[:PAGE_LIMIT])
        delivered = integration_services.discrepancy_delivery_map(page)
        payload = {
            "total": total,
            "issues": [discrepancy_row(d, sent_to_onec_at=delivered.get(d.id)) for d in page],
        }
        return conditional(request, payload)


@extend_schema(request=ForwardSerializer, responses=DiscrepancySerializer)
@api_view(["POST"])
@permission_classes([IsManager])
def forward_issue_view(request, issue_id: int):
    """POST /manager/issues/:id/forward — BR-16, BR-87. Comment mandatory.

    There is no "resolve" endpoint on purpose: BR-17 makes resolution automatic
    when the matching order update arrives, and a manager never closes one by
    hand.
    """
    body = ForwardSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    discrepancy = picking_services.forward_discrepancy(
        issue_id, body.validated_data["comment"], actor=request.user
    )
    return Response(discrepancy_row(discrepancy))


# --------------------------------------------------------------------------
# Reports — doc 04 §5.6, BR-33, BR-43
# --------------------------------------------------------------------------


#: The widest report this endpoint will build, in days.
#:
#: Generous on purpose — a manager comparing this year against last is a real
#: thing to want, and doc 05 §3.10's monthly reconciliation is nowhere near it.
#: What the bound stops is an unbounded scan of every completed position in the
#: installation's history, which is a query anybody can make arbitrarily
#: expensive from the address bar.
MAX_REPORT_DAYS = 732  # two years


def _range_from(request) -> tuple[date, date]:
    """`?from=` and `?to=`, or the last 30 days. Doc 04 §5.6.

    Every one of these was an unenveloped 500 before: `date.fromisoformat` on a
    typo raised `ValueError`, which nothing maps, so a mistyped URL produced a
    stack trace instead of the error envelope doc 02 §5.3 promises for every
    failure. A reversed range was worse than a crash — it reported zero
    completed orders, which reads as a quiet month rather than a bad request.
    """
    today = business_date()
    from_day = _day(request, "from", today - timedelta(days=30))
    to_day = _day(request, "to", today)

    if from_day > to_day:
        raise WmsError(
            "VALIDATION_ERROR",
            {"fields": {"from": "must not be after `to`"},
             "from": from_day.isoformat(), "to": to_day.isoformat()},
        )
    if (to_day - from_day).days > MAX_REPORT_DAYS:
        raise WmsError(
            "VALIDATION_ERROR",
            {"fields": {"to": f"the range must not exceed {MAX_REPORT_DAYS} days"},
             "from": from_day.isoformat(), "to": to_day.isoformat()},
        )
    return from_day, to_day


def _day(request, name: str, fallback: date) -> date:
    raw = request.query_params.get(name)
    if not raw:
        return fallback
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise WmsError(
            "VALIDATION_ERROR", {"fields": {name: "expected YYYY-MM-DD"}, "received": raw}
        ) from None


@extend_schema(responses=ReportSerializer)
@api_view(["GET"])
@permission_classes([IsManager])
def report_view(request):
    from_day, to_day = _range_from(request)
    return Response(report_services.build_report(from_day, to_day))


@extend_schema(
    responses={
        (200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"): (
            OpenApiTypes.BINARY
        )
    }
)
@api_view(["GET"])
@permission_classes([IsManager])
def report_xlsx_view(request):
    from_day, to_day = _range_from(request)
    workbook = report_services.export_xlsx(report_services.build_report(from_day, to_day))
    buffer = io.BytesIO()
    workbook.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="report-{from_day}-{to_day}.xlsx"'
    return response


@extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
@api_view(["GET"])
@permission_classes([IsManager])
def report_pdf_view(request):
    from_day, to_day = _range_from(request)
    report = report_services.build_report(from_day, to_day)
    try:
        pdf = report_services.render_pdf(report)
    except RuntimeError as exc:
        # WeasyPrint's system libraries are a deploy-time concern; the JSON and
        # spreadsheet outputs must not go down with it. Doc 02 §5.3: a picker or
        # manager never sees a raw server message, and both languages come from
        # the server.
        raise WmsError("PDF_RENDERER_UNAVAILABLE") from exc
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="report-{from_day}-{to_day}.pdf"'
    return response
