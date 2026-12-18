"""`manage.py fake_1c <action>` — the driver for `FakeOneCClient`. Doc 02 §6.

This is what makes the fake a demonstration rather than a stub: it simulates 1C
creating, updating, and deleting orders, and it drives them through the **real
webhook path** rather than calling services directly. Signature verification,
idempotency, and the full-order diff all get exercised exactly as they will be
against the real 1C.

    manage.py fake_1c new --count 5
    manage.py fake_1c update 81301
    manage.py fake_1c delete 81301
    manage.py fake_1c reset
"""

import json
import random
import uuid

from django.core.management.base import BaseCommand, CommandError
from django.test import Client

from apps.integration.fake_onec import FakeOneCClient, webhook_body
from apps.integration.services import sign

WEBHOOK_PATH = "/api/1c/webhook"


class Command(BaseCommand):
    help = "Drive the fake 1C: create, update, or delete orders through the webhook."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["new", "update", "delete", "reset", "list"])
        parser.add_argument("number", nargs="?", help="Document number, for update and delete.")
        parser.add_argument("--count", type=int, default=1)
        parser.add_argument("--year", type=int, default=None)
        parser.add_argument("--seed", type=int, default=None)

    def handle(self, *args, **options):
        client = FakeOneCClient()
        action = options["action"]

        if action == "reset":
            client.reset()
            self.stdout.write(self.style.SUCCESS("Fake 1C state cleared."))
            return

        if action == "list":
            for ref in client.list_open_orders():
                self.stdout.write(f"{ref.doc_year}/{ref.doc_number}")
            return

        rng = random.Random(options["seed"])

        if action == "new":
            for _ in range(options["count"]):
                payload = client.generate_order(rng)
                self._post("order.created", payload)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"created {payload['docNumber']} — {payload['customerName']} "
                        f"({len(payload['lines'])} lines)"
                    )
                )
            return

        number = options["number"]
        if not number:
            raise CommandError("A document number is required for update and delete.")
        year = options["year"] or _current_year(client, number)

        if action == "update":
            payload = client.mutate_order(year, number, rng)
            if payload is None:
                raise CommandError(f"The fake 1C has no order {year}/{number}.")
            # BR-81: an update always carries the full order, never a delta.
            self._post("order.updated", payload)
            self.stdout.write(
                self.style.SUCCESS(f"updated {number} ({len(payload['lines'])} lines)")
            )

        elif action == "delete":
            payload = client.delete_order(year, number)
            if payload is None:
                raise CommandError(f"The fake 1C has no order {year}/{number}.")
            # BR-63: deletion is an explicit event; silence never implies it.
            self._post("order.deleted", payload)
            self.stdout.write(self.style.SUCCESS(f"deleted {number}"))

    def _post(self, event_type: str, payload: dict) -> None:
        """Through the front door, signature and all (BR-64, BR-66)."""
        body = json.dumps(webhook_body(event_type, payload), ensure_ascii=False).encode("utf-8")
        response = Client().post(
            WEBHOOK_PATH,
            data=body,
            content_type="application/json",
            headers={
                "X-Signature": sign(body),
                "X-Idempotency-Key": f"{event_type}-{payload['docNumber']}-{uuid.uuid4()}",
            },
            # The test client would otherwise present itself as `testserver`,
            # which ALLOWED_HOSTS rightly refuses.
            SERVER_NAME="localhost",
        )
        if response.status_code >= 400:
            raise CommandError(
                f"Webhook rejected {event_type}: "
                f"{response.status_code} {response.content!r}"
            )


def _current_year(client: FakeOneCClient, number: str) -> int:
    for ref in client.list_open_orders():
        if ref.doc_number == str(number):
            return ref.doc_year
    from datetime import date

    return date.today().year
