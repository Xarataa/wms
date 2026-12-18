"""The 1C integration services. BR-16, BR-58, BR-62 to BR-66, BR-73.

Business rules live here and nowhere else (doc 02 §4).

Two directions, and they are not symmetrical:

* **Outbound** is written to `OutboxEvent` inside the transaction that caused
  it, and delivered to 1C afterwards by `deliver_pending` (BR-62) — never from
  the request itself. That is what lets a discrepancy be forwarded while 1C is
  down without the system ever claiming it told anyone.
* **Inbound** arrives as webhooks, is recorded raw before processing (BR-64),
  and is applied by `apps.orders.services`.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F

from apps.catalog.models import split_product_key
from apps.common.errors import WmsError
from apps.common.timeutils import iso, now
from apps.integration.models import InboxEvent, OutboxEvent, OutboxEventType
from apps.returns.models import FlawedSource

logger = logging.getLogger("wms.integration")


# --------------------------------------------------------------------------
# Signature — BR-66
# --------------------------------------------------------------------------


def sign(raw_body: bytes) -> str:
    """HMAC-SHA256 of the raw body with the shared secret."""
    return hmac.new(
        settings.ONEC_SHARED_SECRET.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()


def verify_signature(raw_body: bytes, provided: str | None) -> None:
    """BR-66. Rejects a missing or wrong signature identically, in constant time."""
    if not provided or not hmac.compare_digest(sign(raw_body), provided.strip()):
        raise WmsError("INVALID_SIGNATURE")


# --------------------------------------------------------------------------
# Outbox — BR-62, BR-73
# --------------------------------------------------------------------------


def enqueue(event_type: str, idempotency_key: str, payload: dict) -> OutboxEvent | None:
    """Queue one event for 1C to collect.

    Call inside the transaction that performs the change it describes, so a
    rollback takes the event with it — a discrepancy can never read as forwarded
    while 1C was never told (BR-16).

    A repeated idempotency key is not an error: it means the same real-world
    fact is being signalled twice, and BR-64 says a replay must cause no harm.
    Returns None in that case.
    """
    payload = {
        "eventType": event_type,
        "idempotencyKey": idempotency_key,
        "occurredAt": iso(now()),
        **payload,
    }
    try:
        with transaction.atomic():
            event = OutboxEvent.objects.create(
                event_type=event_type, idempotency_key=idempotency_key, payload=payload
            )
    except IntegrityError:
        logger.info("outbox_duplicate key=%s", idempotency_key)
        return None
    logger.info("outbox_enqueued type=%s key=%s", event_type, idempotency_key)
    return event


# The brief's §6: at most 100 events per request.
DELIVERY_BATCH_SIZE = 100
# The wait after a failed delivery doubles from the first figure up to the
# second. Five minutes is the ceiling because the dashboard calls an event
# stalled at ten (`OUTBOX_STALLED_MINUTES`): a retry clock slower than that
# would turn a 1C that came back into an alert anyway.
DELIVERY_RETRY_FIRST_SECONDS = 5
DELIVERY_RETRY_MAX_SECONDS = 300


def pending_events(limit: int = DELIVERY_BATCH_SIZE) -> list[OutboxEvent]:
    """Oldest first, which is the order 1C must receive them in (BR-62)."""
    return list(
        OutboxEvent.objects.filter(delivered_at__isnull=True).order_by("created_at", "id")[
            :limit
        ]
    )


def retry_delay_seconds(attempts: int) -> int:
    """5, 10, 20, 40 … seconds, never more than five minutes."""
    if attempts <= 0:
        return 0
    return min(DELIVERY_RETRY_FIRST_SECONDS * 2 ** (attempts - 1), DELIVERY_RETRY_MAX_SECONDS)


def _retry_due(head: OutboxEvent) -> bool:
    if head.attempts == 0 or head.last_attempt_at is None:
        return True
    return (now() - head.last_attempt_at).total_seconds() >= retry_delay_seconds(head.attempts)


def _record_failure(events: list[OutboxEvent], error: str) -> None:
    OutboxEvent.objects.filter(id__in=[e.id for e in events]).update(
        attempts=F("attempts") + 1, last_error=error[:2000], last_attempt_at=now()
    )


def deliver_pending(client=None) -> int:
    """Send 1C everything it has not accepted yet. Returns how many it accepted.

    The brief's §6, rule by rule:

    * **At most 100 per request, oldest first.** Batches go one after another
      until the queue is empty or a batch is not fully accepted.
    * **Listed ids are delivered.** A 200 with no list is the whole batch.
    * **Anything else goes again, from the same place, in the same order** —
      events left out of the list, a non-200, no answer, a timeout. Nothing is
      skipped: the next batch always starts at the oldest event not yet
      accepted, so an event 1C left out is the first thing it sees next time.
    * **The wait grows** (`retry_delay_seconds`) until 1C answers. It is read
      off the head of the queue, because that is the event everything else is
      waiting behind; a call before it is due does nothing.

    Safe to call from more than one place, but not at the same moment from two:
    two senders would each take the same oldest batch. `sync_1c` is the
    one caller, in one process. A duplicate that slipped through would still
    do no harm on 1C's side — every event carries its `idempotencyKey` and the
    brief asks them to ignore a repeat — but the order would not be guaranteed.
    """
    if client is None:
        from apps.integration.client import get_onec_client

        client = get_onec_client()

    delivered = 0
    while True:
        batch = pending_events()
        if not batch or not _retry_due(batch[0]):
            return delivered

        try:
            accepted = client.send_events([serialize_event(e) for e in batch])
        except WmsError as exc:
            _record_failure(batch, exc.code)
            logger.warning(
                "outbox_delivery_failed events=%d head=%s attempt=%d error=%s",
                len(batch), batch[0].idempotency_key, batch[0].attempts + 1, exc.code,
            )
            return delivered

        ids = {e.id for e in batch}
        accepted_ids = ids if accepted is None else ids & set(accepted)
        delivered += OutboxEvent.objects.filter(
            id__in=accepted_ids, delivered_at__isnull=True
        ).update(delivered_at=now(), last_error=None)

        left_out = [e for e in batch if e.id not in accepted_ids]
        if left_out:
            _record_failure(left_out, "NOT_ACCEPTED")
            logger.warning(
                "outbox_delivery_partial accepted=%d left_out=%d head=%s",
                len(accepted_ids), len(left_out), left_out[0].idempotency_key,
            )
            return delivered
        logger.info("outbox_delivered events=%d", len(batch))


def serialize_event(event: OutboxEvent) -> dict:
    return {"eventId": event.id, **event.payload}


# --------------------------------------------------------------------------
# Event builders — BR-58 lives here
#
# Every outbound quantity is in individual sellable units. Pack multipliers are
# expanded before the event is written, so a box can never cross the boundary
# and 1C is never told one was involved.
# --------------------------------------------------------------------------


def enqueue_order_completed(order) -> OutboxEvent | None:
    """BR-05, BR-48, BR-58, BR-73: a signal that the order is collected.

    A person in 1C posts the realization document. The WMS never creates one.

    `completion_count` is in the idempotency key, because **an order can be
    collected more than once**. Doc 01 calls that reversal required behaviour
    rather than an edge case, and keyed on the order id alone the second
    completion was refused as a duplicate and 1C was never told the order went
    out. Each event restates the whole order — every completed line with the
    quantity picked — so 1C acts on the latest and needs no delta.

    The same shape `discrepancy-<id>-forward-<n>` already uses for BR-87, and
    the count starts at 1 for the same reason.
    """
    from apps.accounts.models import User
    from apps.orders.models import PositionStatus

    positions = list(order.positions.filter(status=PositionStatus.COMPLETED))
    picker_ids = set(
        order.positions.filter(scans__voided_at__isnull=True)
        .values_list("scans__user_id", flat=True)
        .distinct()
    )
    pickers = User.objects.filter(id__in={pid for pid in picker_ids if pid})

    return enqueue(
        OutboxEventType.ORDER_COMPLETED,
        f"order-completed-{order.id}-{order.completion_count}",
        {
            "order": {"docYear": order.doc_year, "docNumber": order.doc_number},
            # qty_picked is already a count of individual units: each scan added
            # its multiplier rather than a pack count (BR-39).
            "lines": [
                {**product_fields(p.article_id), "quantityPicked": p.qty_picked}
                for p in positions
            ],
            "completedBy": [
                {"userId": u.id, "fullName": u.full_name} for u in pickers
            ],
        },
    )


def product_fields(article_id: str) -> dict[str, str]:
    """BR-90: name a product to 1C the way 1C can read it.

    Every outbound event carries **brand and article apart**, never the WMS
    product key. The key is ours — a `~` between two halves so a single column
    can be the primary key — and 1C has never heard of it. Sending
    `MOBIL~151776` where their operator expects `151776` would land in their
    document as a part number that matches nothing.

    The brand is sent beside it because the article alone identifies no product
    (two manufacturers share part numbers), and because where a product was
    registered twice at goods-in (BR-92) the pair is the only thing 1C can sum
    across both of its records.
    """
    brand, article = split_product_key(article_id)
    return {"brand": brand, "article": article}


def discrepancy_delivery_map(discrepancies) -> dict[int, str | None]:
    """When 1C actually accepted each forwarded discrepancy. Doc 05 §3.5.

    Forwarding writes an outbox event, and `sync_1c` sends it when 1C
    answers — so there is a gap
    between a manager pressing Forward and the operator having anything to see.
    Doc 05 §3.5 is explicit that the manager must be able to tell the two apart,
    because the natural assumption after clicking Forward is that the operator
    already knows.

    Returns discrepancy id -> delivery time, or `None` where the event is still
    queued. A discrepancy that was never forwarded is simply absent.

    One query for the whole page. The idempotency key is deterministic
    (`discrepancy-{id}-forward-{n}`), so the events can be fetched by key rather
    than by a join on a computed string — and `forward_count` is part of it, so
    a re-forwarded discrepancy reports the delivery of its **latest** event
    rather than the first (BR-87).
    """
    wanted = {
        f"discrepancy-{d.id}-forward-{d.forward_count}": d.id
        for d in discrepancies
        if d.forward_count
    }
    if not wanted:
        return {}

    delivered = OutboxEvent.objects.filter(idempotency_key__in=wanted).values_list(
        "idempotency_key", "delivered_at"
    )
    return {wanted[key]: iso(at) for key, at in delivered}


def enqueue_discrepancy_forwarded(discrepancy, forwarded_by) -> OutboxEvent | None:
    """BR-16, BR-87.

    `forward_count` is in the idempotency key, so forwarding again after an
    edited comment produces a distinct event instead of a silent duplicate.
    """
    position = discrepancy.position
    order = discrepancy.order
    return enqueue(
        OutboxEventType.DISCREPANCY_FORWARDED,
        f"discrepancy-{discrepancy.id}-forward-{discrepancy.forward_count}",
        {
            "order": {"docYear": order.doc_year, "docNumber": order.doc_number},
            # BR-45 keeps a product unique per order, so this identifies the
            # line without ambiguity and the operator knows what to change.
            "line": {
                **product_fields(position.article_id),
                "itemName": position.line_name,
                "quantityRequired": discrepancy.qty_required,
                "quantityFound": discrepancy.qty_found,
            },
            "problem": discrepancy.type,
            "reportedBy": {
                "userId": discrepancy.reported_by_id,
                "fullName": discrepancy.reported_by.full_name,
            },
            "reportedAt": iso(discrepancy.reported_at),
            "managerComment": discrepancy.manager_comment,
            "forwardedBy": {"userId": forwarded_by.id, "fullName": forwarded_by.full_name},
        },
    )


def enqueue_shelved_return(task) -> OutboxEvent | None:
    """BR-26: a good-condition return is back on the shelf, and 1C is told.

    **Sent when the bottle reaches the shelf, not when it reaches the counter.**
    Decided with the user: telling 1C at the counter makes the unit available to
    be ordered while it is still sitting there, and the picker sent to fetch it
    finds nothing. `complete_return_task` is what calls this, once somebody says
    the shelving is done.

    Keyed on the task, so completing it twice cannot credit the stock twice —
    the outbox refuses a repeated idempotency key.

    There was a second function here, `enqueue_good_return`, keyed on the
    `GoodReturn` record instead. Nothing called it, and its docstring was the
    more convincing of the two — it explained the counter-versus-shelf decision
    while this one did not. The two keys are different, so nothing would have
    stopped both firing: a reader following that docstring would have wired it
    up and credited 1C twice for one bottle.
    """
    return enqueue(
        OutboxEventType.STOCK_RETURN_GOOD,
        f"return-shelved-{task.id}",
        {**product_fields(task.article_id), "quantity": task.qty},
    )


def enqueue_write_off(flawed_item) -> OutboxEvent | None:
    """BR-30, BR-57: only a shelf-found unit reduces 1C's stock.

    A customer return left stock when it sold, so nothing is deducted for it.
    The caller decides; this refuses to guess.
    """
    if flawed_item.source != FlawedSource.SHELF_FOUND:
        return None
    return enqueue(
        OutboxEventType.STOCK_WRITE_OFF,
        f"write-off-{flawed_item.id}",
        {
            **product_fields(flawed_item.article_id),
            "quantity": flawed_item.qty,
            "reason": flawed_item.reason,
        },
    )


# --------------------------------------------------------------------------
# Barcodes, from 1C — BR-37, BR-59, BR-61
#
# 1C holds every barcode and its pack size; the WMS keeps a copy of the ones it
# has asked for. They are asked for **after an order arrives**, never inside
# 1C's own webhook (its HTTP service may be busy sending it) and never while a
# picker waits — except for a code nobody has asked about yet, which costs one
# lookup the first time it is scanned. Scanning itself reads only the copy, so
# it is exactly as fast as it was and does not depend on 1C being up.
# --------------------------------------------------------------------------

# How many products one `/barcodes` request names. The same ceiling as an event
# batch, for the same reason: one request that cannot grow without bound.
BARCODE_BATCH_SIZE = 100


def fetch_barcodes_for(keys: list[str], client=None) -> int:
    """Ask 1C for these products' barcodes and keep them. Raises `ONEC_UNAVAILABLE`."""
    from apps.catalog import services as catalog_services

    if not keys:
        return 0
    if client is None:
        from apps.integration.client import get_onec_client

        client = get_onec_client()
    stored = catalog_services.store_barcodes(client.get_barcodes(list(keys)), asked=list(keys))
    logger.info("barcodes_fetched products=%d barcodes=%d", len(keys), stored)
    return stored


def fetch_missing_barcodes(client=None) -> int:
    """Every product on an open order that 1C has not been asked about yet.

    Run by the 1C worker every couple of seconds (`sync_1c`), so an order's
    barcodes are in place moments after it arrives. Once a batch is stored,
    BR-61 is checked for exactly those products: a line 1C has no barcode for
    is blocked, and the managers are told **then**, when the answer is known,
    rather than at intake, when nobody had asked yet. Returns how many products
    were asked about.
    """
    from apps.orders import services as order_services
    from apps.orders.models import Order, OrderStatus, Position

    keys = list(
        Position.objects.filter(
            order__is_deleted=False,
            order__status=OrderStatus.ACTIVE,
            article__barcodes_fetched_at__isnull=True,
        )
        .values_list("article_id", flat=True)
        .distinct()
        .order_by("article_id")[:BARCODE_BATCH_SIZE]
    )
    if not keys:
        return 0
    fetch_barcodes_for(keys, client=client)

    orders = Order.objects.filter(
        is_deleted=False, status=OrderStatus.ACTIVE, positions__article_id__in=keys
    ).distinct()
    for order in orders:
        order_services.flag_catalog_gaps(order, only=set(keys))
    return len(keys)


def ensure_barcode_known(barcode: str, client=None) -> bool:
    """Make sure a scanned code is in the copy, asking 1C once if it is not.

    Called **before** a scan's transaction opens: under SQLite that transaction
    holds the write lock, and a three-second call to 1C inside it would stall
    every picker in the warehouse. False when 1C does not know the code either,
    which the caller reports as `UNKNOWN_BARCODE` exactly as before; 1C being
    unreachable raises `ONEC_UNAVAILABLE`, because "1C could not be asked" is
    not the same answer as "no such barcode".
    """
    from apps.catalog import services as catalog_services
    from apps.catalog.models import Barcode

    if not barcode or Barcode.objects.filter(pk=barcode).exists():
        return True
    if client is None:
        from apps.integration.client import get_onec_client

        client = get_onec_client()
    code = client.lookup_barcode(barcode)
    if code is None:
        return False
    return catalog_services.store_barcodes([code]) == 1


# --------------------------------------------------------------------------
# Inbox — BR-64
# --------------------------------------------------------------------------


class DuplicateEvent(Exception):
    """1C is replaying something already applied. Answer 200 and do nothing."""


def record_inbound(idempotency_key: str, event_type: str, payload: dict) -> InboxEvent:
    """Insert before processing, so a parsing bug is diagnosable and replayable.

    Returns the row to process: a new one, or the one an earlier attempt left
    behind. Raises `DuplicateEvent` only when this key has already been applied
    **successfully** (BR-64).

    **A key that has been seen is not the same thing as a message that has been
    applied**, and treating them as one lost orders. The row is committed before
    processing — deliberately, so a failure stays diagnosable — so any failure
    after that point left a row behind. Every later delivery of that key then
    collided with it and was answered `200 {"status": "duplicate"}`: 1C was told
    the order had been accepted, the WMS did not have it, and nothing anywhere
    said so. A transient failure became a permanent one, and the retry that
    should have healed it was the mechanism that sealed it.

    So a stored row short-circuits only when it finished cleanly. Two shapes of
    failure are retried instead:

    * `error` set — an attempt ran and was refused or threw.
    * `processed_at` still NULL — an attempt never finished at all. A killed
      worker, a timeout, a restart mid-request. This is the most transient
      failure there is and the one that leaves no stamp to find.

    Retrying is safe because every handler is idempotent by construction:
    `apply_order_payload` compares against the stored copy rather than
    incrementing, `delete_order` returns early on an order already deleted, and
    `upsert_article` leaves alone every field a message says nothing about. Two
    deliveries racing therefore cost a second pass, never a second effect.

    A deterministic failure — 1C sending a quantity of zero, say — now fails
    identically on every delivery, which is the honest answer. Before, they were
    refused once and told `duplicate` for ever afterwards, which reads as
    acceptance.

    `attempts` counts the deliveries, so a message failing for the fiftieth time
    is distinguishable from one failing for the first. It is the same column
    `OutboxEvent` carries for the same reason, in the other direction.
    """
    if not idempotency_key:
        raise WmsError("IDEMPOTENCY_KEY_REQUIRED")
    try:
        with transaction.atomic():
            return InboxEvent.objects.create(
                idempotency_key=idempotency_key,
                event_type=event_type,
                payload=payload,
                attempts=1,
            )
    except IntegrityError as exc:
        stored = InboxEvent.objects.filter(pk=idempotency_key).first()
        if stored is None:
            raise  # some other constraint, and not ours to read as a replay
        if stored.processed_at is not None and not stored.error:
            raise DuplicateEvent(idempotency_key) from exc

        # **The stored payload is what gets reprocessed, not the body of this
        # request.** The key identifies the message (BR-64), which is the whole
        # of what `test_a_replayed_webhook_changes_nothing` fixes in place: a
        # second delivery carrying a different body must not apply that body.
        # Keeping the first one also keeps the row and what ran against it in
        # agreement, which is what somebody debugging this actually reads.
        stored.attempts = F("attempts") + 1
        stored.save(update_fields=["attempts"])
        stored.refresh_from_db(fields=["attempts"])
        logger.warning(
            "inbox_retry key=%s type=%s attempt=%d previous_error=%s",
            idempotency_key,
            stored.event_type,
            stored.attempts,
            stored.error,
        )
        return stored


def mark_processed(event: InboxEvent, error: str | None = None) -> None:
    """Close off one attempt. `error=None` on a retry that finally succeeded."""
    event.processed_at = now()
    event.error = error
    event.save(update_fields=["processed_at", "error"])
