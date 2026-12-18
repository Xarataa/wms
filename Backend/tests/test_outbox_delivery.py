"""The WMS sends its events to 1C. BR-62, the 1C brief's §6.

`deliver_pending` is driven here against a scripted 1C, so each test is one
sentence of the brief: what counts as delivered, what goes again, in what order,
and how long the WMS waits before it does.
"""

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command

from apps.common.errors import WmsError
from apps.common.timeutils import now
from apps.integration import services
from apps.integration.models import OutboxEvent

pytestmark = pytest.mark.django_db


class Scripted1C:
    """Answers each `send_events` with the next scripted reply.

    A reply is a list of accepted ids, `None` (200 with no list, the whole
    batch), `"all"` (every id it was sent), or `"down"` (no answer at all).
    """

    def __init__(self, *replies):
        self.replies = list(replies)
        self.batches: list[list[dict]] = []

    def send_events(self, events):
        self.batches.append(events)
        reply = self.replies.pop(0) if self.replies else "all"
        if reply == "down":
            raise WmsError("ONEC_UNAVAILABLE")
        if reply == "all":
            return [e["eventId"] for e in events]
        return reply


def queue(n: int) -> list[OutboxEvent]:
    return [
        services.enqueue("stock_return_good", f"return-shelved-{i}", {"article": "151776"})
        for i in range(n)
    ]


def undelivered() -> list[int]:
    return list(
        OutboxEvent.objects.filter(delivered_at__isnull=True)
        .order_by("created_at", "id")
        .values_list("id", flat=True)
    )


def test_br62_each_event_goes_out_with_its_id_type_key_and_time():
    """The brief's §6 example shape: `eventId`, `eventType`, `idempotencyKey`,
    `occurredAt`, then the event's own fields."""
    (event,) = queue(1)
    onec = Scripted1C("all")

    services.deliver_pending(client=onec)

    sent = onec.batches[0][0]
    assert sent["eventId"] == event.pk
    assert sent["eventType"] == "stock_return_good"
    assert sent["idempotencyKey"] == "return-shelved-0"
    assert sent["occurredAt"]
    assert sent["article"] == "151776"


def test_br62_accepted_ids_are_delivered_and_not_sent_again():
    queue(3)
    onec = Scripted1C("all")

    assert services.deliver_pending(client=onec) == 3
    assert undelivered() == []

    services.deliver_pending(client=onec)
    assert len(onec.batches) == 1, "nothing left, so nothing sent"


def test_br62_a_200_without_a_list_is_the_whole_batch():
    queue(2)

    assert services.deliver_pending(client=Scripted1C(None)) == 2
    assert undelivered() == []


def test_br62_at_most_a_hundred_per_request_oldest_first():
    events = queue(230)
    onec = Scripted1C("all", "all", "all")

    services.deliver_pending(client=onec)

    assert [len(b) for b in onec.batches] == [100, 100, 30]
    sent = [e["eventId"] for b in onec.batches for e in b]
    assert sent == [e.pk for e in events]


def test_br62_an_event_left_out_is_the_first_thing_sent_next_time():
    """Nothing is skipped and the order is kept: the next batch starts at the
    oldest event 1C has not accepted."""
    first, second, third = queue(3)
    onec = Scripted1C([first.pk, third.pk], "all")

    services.deliver_pending(client=onec)
    assert undelivered() == [second.pk]

    OutboxEvent.objects.filter(pk=second.pk).update(last_attempt_at=now() - timedelta(hours=1))
    services.deliver_pending(client=onec)

    assert [e["eventId"] for e in onec.batches[1]] == [second.pk]
    assert undelivered() == []


def test_br62_ids_1c_was_not_sent_are_ignored():
    (event,) = queue(1)

    services.deliver_pending(client=Scripted1C([event.pk, 999_999]))

    assert undelivered() == []


def test_br62_no_answer_leaves_everything_queued_and_records_why():
    events = queue(2)

    assert services.deliver_pending(client=Scripted1C("down")) == 0

    assert undelivered() == [e.pk for e in events]
    head = OutboxEvent.objects.get(pk=events[0].pk)
    assert head.attempts == 1
    assert head.last_error == "ONEC_UNAVAILABLE"
    assert head.last_attempt_at is not None


def test_br62_a_retry_waits_and_the_wait_grows():
    queue(1)
    onec = Scripted1C("down", "down", "all")

    services.deliver_pending(client=onec)
    services.deliver_pending(client=onec)  # straight away: not due, not sent
    assert len(onec.batches) == 1

    head = OutboxEvent.objects.get()
    OutboxEvent.objects.filter(pk=head.pk).update(
        last_attempt_at=now() - timedelta(seconds=services.retry_delay_seconds(1))
    )
    services.deliver_pending(client=onec)
    assert len(onec.batches) == 2

    # Second failure: the next wait is twice the first, so the first wait's
    # length is no longer enough.
    OutboxEvent.objects.filter(pk=head.pk).update(
        last_attempt_at=now() - timedelta(seconds=services.retry_delay_seconds(1))
    )
    services.deliver_pending(client=onec)
    assert len(onec.batches) == 2


def test_br62_the_wait_doubles_and_stops_at_five_minutes():
    assert [services.retry_delay_seconds(n) for n in range(0, 5)] == [0, 5, 10, 20, 40]
    assert services.retry_delay_seconds(50) == 300


def test_br62_a_successful_delivery_clears_the_last_error():
    queue(1)
    onec = Scripted1C("down", "all")
    services.deliver_pending(client=onec)
    OutboxEvent.objects.update(last_attempt_at=now() - timedelta(hours=1))

    services.deliver_pending(client=onec)

    event = OutboxEvent.objects.get()
    assert event.delivered_at is not None
    assert event.last_error is None


def test_br62_an_event_queued_in_a_rolled_back_transaction_never_leaves():
    """Written in the transaction that caused it (BR-16): a rollback takes it."""
    from django.db import transaction

    with pytest.raises(RuntimeError):
        with transaction.atomic():
            queue(1)
            raise RuntimeError("the warehouse action failed")

    onec = Scripted1C("all")
    services.deliver_pending(client=onec)
    assert onec.batches == []


def test_the_command_delivers_through_the_configured_adapter(tmp_path, settings):
    """`manage.py sync_1c` with the fake 1C drains the queue, which is
    what a demonstration machine relies on."""
    settings.ONEC_ADAPTER = "fake"
    settings.FAKE_ONEC_STATE_PATH = str(tmp_path / "fake_1c.json")
    queue(2)

    out = StringIO()
    call_command("sync_1c", stdout=out)

    assert "delivered=2" in out.getvalue()
    assert undelivered() == []


def test_the_1c_endpoints_no_longer_include_a_queue_to_collect(api):
    """1C polls nothing (the brief's §6). The two routes it used are gone, so a
    1C side still built the old way fails loudly rather than finding an empty
    queue for ever."""
    assert api.get("/api/1c/outbox").status_code == 404
    assert api.post("/api/1c/outbox/ack", {}, format="json").status_code == 404
