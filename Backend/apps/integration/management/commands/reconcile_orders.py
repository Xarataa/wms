"""`manage.py reconcile_orders` — every 30 minutes. Doc 02 §7, BR-65, risk R-9.

Webhooks lose messages silently, and nothing polls the inbound side, so without
this nothing would notice. Compares the WMS's open orders against
`list_open_orders()` and raises a manager alert on divergence.

Reports rather than repairs: an automatic re-pull could mask a systematic
delivery failure, and BR-65 asks for comparison, not silent correction.
"""

from django.core.management.base import BaseCommand

from apps.integration.client import get_onec_client
from apps.notifications import services as notify
from apps.notifications.models import NotificationType
from apps.orders.models import Order, OrderStatus


class Command(BaseCommand):
    help = "Compare WMS open orders against 1C and alert on divergence."

    def add_arguments(self, parser):
        parser.add_argument(
            "--resync",
            action="store_true",
            help="Also pull any order 1C has that the WMS is missing.",
        )

    def handle(self, *args, **options):
        client = get_onec_client()

        theirs = {(ref.doc_year, ref.doc_number) for ref in client.list_open_orders()}
        ours = {
            (year, number)
            for year, number in Order.objects.filter(
                is_deleted=False, status=OrderStatus.ACTIVE
            ).values_list("doc_year", "doc_number")
        }

        missing_here = sorted(theirs - ours)   # 1C has it, the WMS never heard
        missing_there = sorted(ours - theirs)  # the WMS holds work 1C closed

        if options["resync"] and missing_here:
            from apps.orders.services import apply_order_payload

            for year, number in missing_here:
                payload = client.get_order(year, number)
                if payload:
                    apply_order_payload(payload)
                    self.stdout.write(f"resynced {year}/{number}")

        if missing_here or missing_there:
            notify.notify_managers(
                type=NotificationType.RECONCILE_DIVERGENCE,
                title="შეუთანხმებლობა 1C-სთან",
                body="; ".join(
                    clause
                    for clause in (
                        _clause("1C-ში არის", missing_here, "რომელიც WMS-ს არ აქვს"),
                        _clause("WMS-ში ღიაა", missing_there, "რომელიც 1C-ს დახურული აქვს"),
                    )
                    if clause
                )
                + ".",
            )
            # The numbers again in the log, uncapped, because this is where
            # somebody goes to act on the alert.
            self.stderr.write(
                f"divergence missing_here={_numbers(missing_here)} "
                f"missing_there={_numbers(missing_there)}"
            )

        self.stdout.write(
            f"missing_here={len(missing_here)} missing_there={len(missing_there)}"
        )


#: How many order numbers fit in a banner before it stops being readable.
NAMED_IN_ALERT = 5


def _numbers(refs) -> str:
    return ", ".join(number for _year, number in refs) or "—"


def _clause(lead: str, refs, tail: str) -> str:
    """One half of the alert, naming the orders rather than only counting them.

    The alert used to carry counts alone — *1C has 1 order the WMS does not* —
    which a manager cannot act on: it does not say which order, and this is the
    only signal that an order went missing between the two systems. Recovering
    one then meant a shell and somebody who already knew to go looking.

    Capped, because the failure this exists to catch is one or two orders and a
    banner listing forty is a banner nobody reads. The count leads, so a large
    divergence still reads as large, and the log line beside it carries them all.
    """
    if not refs:
        return ""
    shown = ", ".join(number for _year, number in refs[:NAMED_IN_ALERT])
    if len(refs) > NAMED_IN_ALERT:
        shown += f" და კიდევ {len(refs) - NAMED_IN_ALERT}"
    return f"{lead} {len(refs)} შეკვეთა, {tail}: {shown}"
