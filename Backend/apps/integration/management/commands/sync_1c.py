"""`manage.py sync_1c` — the WMS's own work towards 1C. BR-37, BR-62.

Two jobs, both of which must happen without anybody waiting on them:

* **Send events** (the 1C brief's §6): everything 1C has not accepted, at most
  100 per request, oldest first, with a growing wait while 1C is not answering.
* **Fetch barcodes**: for every product on an open order that 1C has not been
  asked about yet, so an order's codes are in place moments after it arrives.

One pass by default. With `--loop` it repeats every `--interval` seconds, which
is how it runs in production (`deploy/wms-1c.service`) and in Docker. A pass
with nothing to do costs two indexed queries and no call to 1C.

**Exactly one of these may run.** Two would both take the same oldest batch of
events, and 1C would receive it twice, possibly out of order.
"""

import logging
import signal
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.common.errors import WmsError
from apps.integration import services

logger = logging.getLogger("wms.integration")

# After 1C fails to answer a barcode request, how long to leave it before
# asking again. Events keep their own, growing wait (`retry_delay_seconds`).
BARCODE_RETRY_SECONDS = 30


class Command(BaseCommand):
    help = "Send events to 1C and fetch barcodes for new orders from 1C."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Keep going until stopped.")
        parser.add_argument(
            "--interval", type=float, default=2.0, help="Seconds between passes with --loop."
        )

    def handle(self, *args, **options):
        if not options["loop"]:
            delivered = services.deliver_pending()
            try:
                asked = self._fetch_barcodes()
            except WmsError as exc:
                asked = exc.code
            self.stdout.write(f"delivered={delivered} barcodes_asked={asked}")
            return

        stopping = False

        def stop(*_):
            nonlocal stopping
            stopping = True

        # systemd and Docker both stop with SIGTERM. Finishing the pass in hand
        # rather than dying inside it means a batch 1C accepted is never left
        # unmarked, which would only cost a duplicate — but costs nothing to avoid.
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)

        barcodes_paused_until = 0.0
        self.stdout.write(f"syncing with 1C every {options['interval']}s")
        while not stopping:
            # A process that lives for weeks must not hold one connection for
            # weeks: PostgreSQL restarts, and Django only drops a dead
            # connection when asked to.
            close_old_connections()
            try:
                services.deliver_pending()
            except Exception:  # noqa: BLE001 — a bad pass must not end delivery
                logger.exception("outbox_delivery_pass_crashed")
            if time.monotonic() >= barcodes_paused_until:
                try:
                    self._fetch_barcodes()
                except WmsError:
                    barcodes_paused_until = time.monotonic() + BARCODE_RETRY_SECONDS
                except Exception:  # noqa: BLE001
                    logger.exception("barcode_fetch_pass_crashed")
                    barcodes_paused_until = time.monotonic() + BARCODE_RETRY_SECONDS
            time.sleep(options["interval"])

    @staticmethod
    def _fetch_barcodes() -> int:
        """Batches of products until none is left unasked. Raises on 1C down."""
        total = 0
        while asked := services.fetch_missing_barcodes():
            total += asked
        return total
