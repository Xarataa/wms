"""Choosing the 1C adapter. Doc 02 §6.

The factory lives here rather than beside the interface because putting it in
`onec.py` made that module import `fake_onec`, while `fake_onec` imports `onec`
for the base class and payload types — the only true import cycle in the
codebase. It worked only because the import was hidden inside the function.

Splitting it keeps each direction honest:

    onec.py       interface, payload types, RealOneCClient  (imports neither)
    fake_onec.py  FakeOneCClient                            -> onec
    client.py     get_onec_client()                         -> onec, fake_onec
"""

from django.conf import settings

from apps.integration.fake_onec import FakeOneCClient
from apps.integration.onec import OneCClient, RealOneCClient


def get_onec_client() -> OneCClient:
    """`ONEC_ADAPTER=fake` runs the whole system with zero 1C access.

    That is not test scaffolding: it is the mitigation for risks R-1 and R-2,
    and it is what lets every milestone but the real-1C switch proceed while
    the client's developers work in parallel.
    """
    if settings.ONEC_ADAPTER == "real":
        return RealOneCClient(
            settings.ONEC_BASE_URL,
            settings.ONEC_SHARED_SECRET,
            settings.ONEC_TIMEOUT_SECONDS,
        )
    return FakeOneCClient()
