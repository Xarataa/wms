"""Polled endpoints must not scale their query count with the data.

Doc 02 §3.3 chose polling over server-sent events on an explicit premise:
"Ten users refreshing every 3 seconds produce about 3.3 requests per second,
each an indexed read of a few rows. That is nothing."

That only holds while a request costs a fixed number of queries. Each of these
endpoints used to issue one extra query per order, per position, or per picker,
so the cost grew with the warehouse. These tests add data and assert the query
count does not move.
"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Role, Team, User
from apps.catalog.models import Article, Barcode, Department
from apps.common.timeutils import now
from apps.orders.models import Channel, Order, Position

pytestmark = pytest.mark.django_db


def queries_for(api, path):
    with CaptureQueriesContext(connection) as captured:
        response = api.get(path)
    assert response.status_code == 200, response.content[:200]
    return len(captured.captured_queries)


def make_orders(article, count, *, start=1000):
    """Distributor orders sharing a customer, so BR-11 grouping really applies."""
    for i in range(count):
        order = Order.objects.create(
            doc_year=2026, doc_number=str(start + i),
            customer_code="01000000001", customer_name="შპს ტესტი",
            channel=Channel.DISTRIBUTOR, driver_name="ლაშა",
            order_date=now().date(), business_date=now().date(),
            group_key=f"01000000001|{now().date()}", received_at=now(),
        )
        Position.objects.create(
            order=order, article=article, line_name=article.name,
            department=Department.OILS, qty_required=5,
        )


def test_the_picker_order_list_does_not_scale_with_the_number_of_orders(
    api, oils_picker, clocked_in, oil_article, order
):
    """BR-11 group numbers were fetched once per card."""
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    make_orders(oil_article, 3)
    few = queries_for(api, "/api/orders")

    make_orders(oil_article, 25, start=2000)
    many = queries_for(api, "/api/orders")

    assert many == few, f"query count grew with orders: {few} -> {many}"


def test_the_order_detail_does_not_scale_with_the_number_of_positions(
    api, oils_picker, clocked_in, oil_article, order, position
):
    """BR-61's `hasBarcodes` ran an EXISTS per position."""
    api.post("/api/auth/login", {"username": "gio", "password": "picker-pass-1"}, format="json")

    few = queries_for(api, f"/api/orders/{order.pk}")

    for i in range(20):
        extra = Article.objects.create(
            article=f"EXTRA-{i}", name=f"extra {i}",
            department=Department.OILS, department_reviewed=True,
        )
        Barcode.objects.create(barcode=f"999000000{i:04d}", article=extra, multiplier=1)
        Position.objects.create(
            order=order, article=extra, line_name=extra.name,
            department=Department.OILS, qty_required=2,
        )

    many = queries_for(api, f"/api/orders/{order.pk}")
    assert many == few, f"query count grew with positions: {few} -> {many}"


def test_the_manager_article_list_does_not_scale_with_the_catalogue(api, manager, oil_article):
    """`hasBarcodes` is a property, and a five-hundred-row list ran it per row.

    The catalogue is the largest table in the system — a few thousand articles —
    and this is the one manager screen where an EXISTS per row is not a rounding
    error.
    """
    api.post("/api/auth/login", {"username": "nino", "password": "manager-pass-1"}, format="json")

    few = queries_for(api, "/api/manager/articles")

    Article.objects.bulk_create(
        Article(
            # BR-90: `bulk_create` bypasses `Model.save()`, so the key it
            # derives has to be given here. Without it every row keys on the
            # same empty brand and the second insert collides.
            key=f"FEBI~BULK-{i:04d}",
            brand="FEBI",
            article=f"BULK-{i:04d}",
            name=f"FEBI - ნაწილი {i}",
            department=Department.PARTS,
        )
        for i in range(50)
    )

    many = queries_for(api, "/api/manager/articles")
    assert many == few, f"query count grew with the catalogue: {few} -> {many}"


def test_the_manager_picker_list_does_not_scale_with_the_team_size(api, manager, oils_picker):
    """The picker KPI ran three COUNT queries per person."""
    api.post("/api/auth/login", {"username": "nino", "password": "manager-pass-1"}, format="json")

    few = queries_for(api, "/api/manager/pickers")

    for i in range(10):
        person = User(
            username=f"extra{i}", first_name=f"Extra{i}",
            role=Role.PICKER, team=Team.PARTS,
        )
        person.set_password("picker-pass-x")
        person.save()

    many = queries_for(api, "/api/manager/pickers")
    assert many == few, f"query count grew with pickers: {few} -> {many}"


def test_the_manager_dashboard_does_not_scale_with_pickers_on_shift(
    api, manager, oils_picker, second_oils_picker, parts_picker
):
    """The dashboard is polled every 3 s and ran the KPI once per picker on shift."""
    from apps.accounts.services import clock_in

    api.post("/api/auth/login", {"username": "nino", "password": "manager-pass-1"}, format="json")

    clock_in(oils_picker)
    few = queries_for(api, "/api/manager/dashboard")

    clock_in(second_oils_picker)
    clock_in(parts_picker)
    many = queries_for(api, "/api/manager/dashboard")

    assert many == few, f"query count grew with pickers on shift: {few} -> {many}"
