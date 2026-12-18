"""Production settings. `DJANGO_SETTINGS_MODULE=config.settings.prod`.

Doc 02 §11: one small VM, gunicorn sync workers behind Caddy, which terminates
TLS and forwards the original scheme.
"""

import os

from config.settings.base import *  # noqa: F403
from config.settings.base import (
    DEV_ONEC_SECRET_PLACEHOLDER,
    DEV_SECRET_KEY_PLACEHOLDER,
    ONEC_ADAPTER,
    ONEC_BASE_URL,
    ONEC_SHARED_SECRET,
    SECRET_KEY,
)

DEBUG = False

# --------------------------------------------------------------------------
# What must never reach a deployed machine
#
# Every check below fails at import, because that is the last moment any of them
# is still cheap to fix. A development default that boots is a development
# default that runs for months, and each of these is silent once it does:
# nothing about a running system says the secret is public or the stock numbers
# are invented.
# --------------------------------------------------------------------------

# Sessions, CSRF tokens, and password reset links are all derived from this key,
# so booting with the placeholder would quietly make every one of them
# forgeable.
if SECRET_KEY in (DEV_SECRET_KEY_PLACEHOLDER, "", None):
    raise RuntimeError(
        "SECRET_KEY is unset or still the development placeholder. "
        "Set a long random SECRET_KEY before starting production."
    )

# BR-66: this secret is the whole of the authentication on `/1c/*`. It signs
# every webhook body, and it is what the outbox checks before handing over every
# open order and customer name.
#
# Its placeholder is committed to this repository, so a machine that boots with
# it leaves those routes open to anyone who has read the source — able to
# create, rewrite, or delete any order the warehouse holds. Doc 02 §11 also puts
# an IP restriction in front of them, but that is a second layer, it lives in
# Caddy's configuration on a different machine, and it is not this one.
if ONEC_SHARED_SECRET in (DEV_ONEC_SECRET_PLACEHOLDER, "", None):
    raise RuntimeError(
        "ONEC_SHARED_SECRET is unset or still the development placeholder. "
        "Set the secret shared with the client's 1C before starting production."
    )

# Which 1C adapter, said out loud.
#
# `base.py` defaults to `fake`, which is right everywhere else and dangerous
# here. `FakeOneCClient.get_stock` answers with a hash of the product key — a
# stable, entirely plausible number between 12 and 491 — so a production machine
# that never had `ONEC_ADAPTER` set shows managers and pickers **invented stock
# levels that look real and never change**. Nothing on the screen says
# otherwise, and BR-82's whole claim is that the figure is live from 1C.
#
# Refusing `fake` outright would be the wrong fix: doc 02 §6 makes it the
# mitigation for risks R-1 and R-2, and running on it is how the warehouse works
# while the client's 1C developers are still building their side. So what is required
# is that somebody **chose** an adapter, not that they chose `real`.
#
# Read from the environment rather than from the imported value, which cannot
# tell an explicit `fake` from the default one. `load_dotenv` in `base.py` has
# already folded any `.env` into `os.environ` by this point, so a value set
# either way is seen.
_chosen_adapter = os.environ.get("ONEC_ADAPTER", "").strip()
if _chosen_adapter not in ("real", "fake"):
    raise RuntimeError(
        "ONEC_ADAPTER must be set to 'real' or 'fake' in production, and is "
        f"{_chosen_adapter or 'unset'}. Left unset the fake 1C runs, and it "
        "reports invented stock levels that look entirely plausible."
    )

# A real adapter with nowhere to call is not a configuration that degrades — it
# is every stock lookup answering ONEC_UNAVAILABLE, for a reason no log line
# names.
if ONEC_ADAPTER == "real" and not ONEC_BASE_URL:
    raise RuntimeError(
        "ONEC_ADAPTER is 'real' but ONEC_BASE_URL is empty. "
        "Set the address of the client's 1C service before starting production."
    )

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Safe alongside the proxy header above: Caddy forwards the original scheme, so
# Django sees HTTPS and does not redirect in a loop.
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# Deliberately off. Preloading is submitted to browser vendors and is difficult
# to reverse; a year of HSTS plus subdomains is the protection, and preload is a
# separate decision for whoever owns the domain.
SECURE_HSTS_PRELOAD = False
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
