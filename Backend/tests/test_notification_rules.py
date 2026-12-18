"""Notification fan-out rules. BR-35, BR-53, BR-76. Doc 02 §10."""

import pytest

from apps.accounts.services import clock_in, clock_out
from apps.catalog.models import Department
from apps.notifications import services
from apps.notifications.models import Notification, NotificationType
from apps.orders.models import PositionStatus
from apps.orders.services import apply_order_payload
from tests.conftest import line, onec_order

pytestmark = pytest.mark.django_db


def test_br53_a_picker_who_never_clocked_in_is_not_notified(
    oil_article, oils_picker, parts_picker
):
    """The regression this guards: `shifts__clocked_out_at__isnull=True` is a
    LEFT JOIN, so a picker with no shift rows at all matches a NULL
    `clocked_out_at` and would be notified while off duty."""
    apply_order_payload(onec_order(lines=[line(oil_article.article, oil_article.name, 2)]))

    assert Notification.objects.filter(user=oils_picker).count() == 0
    assert Notification.objects.filter(user=parts_picker).count() == 0


def test_br53_only_clocked_in_pickers_are_notified(oil_article, oils_picker, second_oils_picker):
    clock_in(oils_picker)

    apply_order_payload(onec_order(lines=[line(oil_article.article, oil_article.name, 2)]))

    assert Notification.objects.filter(user=oils_picker).count() == 1
    assert Notification.objects.filter(user=second_oils_picker).count() == 0


def test_br53_clocking_out_stops_the_notifications(oil_article, oils_picker):
    clock_in(oils_picker)
    clock_out(oils_picker)

    apply_order_payload(onec_order(lines=[line(oil_article.article, oil_article.name, 2)]))

    assert Notification.objects.filter(user=oils_picker).count() == 0


def test_br35_every_affected_team_hears_about_a_new_order(
    oil_article, parts_article, oils_picker, parts_picker
):
    clock_in(oils_picker)
    clock_in(parts_picker)

    apply_order_payload(
        onec_order(
            lines=[
                line(oil_article.article, oil_article.name, 2),
                line(parts_article.article, parts_article.name, 1),
            ]
        )
    )

    assert Notification.objects.filter(user=oils_picker).count() == 1
    assert Notification.objects.filter(user=parts_picker).count() == 1


def test_br35_an_unaffected_team_is_left_alone(oil_article, oils_picker, parts_picker):
    clock_in(oils_picker)
    clock_in(parts_picker)

    apply_order_payload(onec_order(lines=[line(oil_article.article, oil_article.name, 2)]))

    assert Notification.objects.filter(user=oils_picker).count() == 1
    assert Notification.objects.filter(user=parts_picker).count() == 0


def test_br12_a_both_department_order_reaches_each_team():
    assert services.teams_for_departments({Department.BOTH}) == {"oils", "parts"}
    assert services.teams_for_departments({Department.OILS}) == {"oils"}
    assert services.teams_for_departments({Department.PARTS}) == {"parts"}


def test_br76_managers_hear_about_discrepancies(position, clocked_in, manager):
    from apps.picking.services import claim_position, report_not_found

    claim_position(clocked_in, position.pk)
    report_not_found(clocked_in, position.pk)

    notification = Notification.objects.get(
        user=manager, type=NotificationType.DISCREPANCY_REPORTED
    )
    assert clocked_in.full_name in notification.body


def test_br76_managers_are_notified_regardless_of_shift(position, clocked_in, manager):
    """A manager is not a picker; BR-53's clocked-in gate does not apply."""
    from apps.picking.services import claim_position, report_insufficient

    assert manager.open_shift is None
    claim_position(clocked_in, position.pk)
    report_insufficient(clocked_in, position.pk, 3)

    assert Notification.objects.filter(user=manager).exists()


def test_br76_managers_hear_about_flawed_items(oil_article, clocked_in, manager):
    import io

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    from apps.returns.models import FlawedSource
    from apps.returns.services import record_flawed

    buffer = io.BytesIO()
    Image.new("RGB", (100, 100)).save(buffer, format="JPEG")
    record_flawed(
        clocked_in,
        article_id=oil_article.pk,
        qty=1,
        reason="დაზიანება",
        photo=SimpleUploadedFile("d.jpg", buffer.getvalue(), content_type="image/jpeg"),
        source=FlawedSource.SHELF_FOUND,
    )

    assert Notification.objects.filter(
        user=manager, type=NotificationType.FLAWED_REPORTED
    ).exists()


def test_br61_a_catalog_gap_is_raised_when_1c_answers_not_at_the_shelf(db, manager):
    """The manager hears about it as soon as 1C says it has no barcode for the
    product (BR-37) — with a picker nowhere near it."""
    from apps.integration.services import fetch_missing_barcodes

    class NoBarcodes1C:
        def get_barcodes(self, keys):
            return []

    apply_order_payload(onec_order(lines=[line("NO-BARCODE-1", "ახალი პროდუქტი", 1)]))
    assert not Notification.objects.filter(type=NotificationType.CATALOG_GAP).exists(), (
        "nobody has asked 1C yet, so it is not a gap yet"
    )

    fetch_missing_barcodes(client=NoBarcodes1C())

    notification = Notification.objects.get(
        user=manager, type=NotificationType.CATALOG_GAP
    )
    assert "NO-BARCODE-1" in notification.body


def test_a_force_release_tells_the_affected_picker(position, clocked_in, manager):
    from apps.picking.services import claim_position, force_release

    claim_position(clocked_in, position.pk)
    force_release(position.pk, actor=manager)

    assert Notification.objects.filter(
        user=clocked_in, type=NotificationType.FORCE_RELEASED
    ).exists()


def test_a_picker_is_told_when_1c_closes_the_position_under_them(
    position, clocked_in, oil_article, order
):
    """A force-release (BR-06) and a reassignment (BR-74) both say what
    happened. Reducing a line to what the picker had already collected took the
    position away in silence — the lock banner simply vanished, which reads as
    the app losing their work rather than as 1C having changed the order.
    """
    from apps.orders.services import apply_order_payload
    from apps.picking.services import claim_position, record_scan
    from tests.conftest import line, new_uuid, onec_order

    claim_position(clocked_in, position.pk)
    for _ in range(4):
        record_scan(clocked_in, position.pk, "4620000000012", new_uuid())

    # 1C reduces the line to exactly what they have collected.
    apply_order_payload(
        onec_order(
            doc_number=order.doc_number,
            lines=[line(oil_article.article, oil_article.name, 4)],
        )
    )

    position.refresh_from_db()
    assert position.status == PositionStatus.COMPLETED
    assert position.holder_id is None
    assert Notification.objects.filter(user=clocked_in).exists(), (
        "the banner cannot just disappear"
    )
