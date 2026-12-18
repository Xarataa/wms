"""
Shared Django settings for the WMS backend.

Derives from Docs/02-technical-specification.md §3, §5, §11 and
Docs/03-database-schema.md §1. `dev.py` and `prod.py` import everything from
here and change only what genuinely differs between environments.
"""

from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from config.env import env_bool, env_int, env_list, env_str
from config.logging import logging_config

BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_dotenv(BASE_DIR / ".env")

# --------------------------------------------------------------------------
# Core
# --------------------------------------------------------------------------

# The development placeholders, named rather than typed inline.
#
# `prod.py` refuses to boot on either of them, and it can only do that by
# comparing against a string. Written out in both files, the two drift the first
# time somebody edits one — and a guard that has quietly stopped matching is
# worse than no guard at all, because it still reads as protection.
DEV_SECRET_KEY_PLACEHOLDER = "dev-insecure-key-change-me"
DEV_ONEC_SECRET_PLACEHOLDER = "dev-1c-secret"

SECRET_KEY = env_str("SECRET_KEY", env_str("SESSION_SECRET", DEV_SECRET_KEY_PLACEHOLDER))
DEBUG = env_bool("DEBUG", False)
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", ["localhost", "127.0.0.1", "[::1]"])

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "django.contrib.admin",
    "django.contrib.messages",
    "rest_framework",
    "corsheaders",
    "drf_spectacular",
    "apps.common",
    "apps.accounts",
    "apps.catalog",
    "apps.orders",
    "apps.picking",
    "apps.returns",
    "apps.reports",
    "apps.integration",
    "apps.notifications",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # `X_FRAME_OPTIONS` in prod.py is inert without this: the setting names the
    # header value, but only the middleware actually sends it.
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --------------------------------------------------------------------------
# Database — doc 02 §3.1, doc 03 §1
#
# **Two engines, and the choice is explicit.** SQLite is the default because it
# is what `manage.py` on a laptop and the 932-test suite run against, and doc 02
# §10 requires the concurrency tests to keep hitting a real SQLite file — that
# is where the BR-01 and BR-40 arguments were settled. PostgreSQL is what the
# Docker stack and any shared machine run, because SQLite's one-writer-at-a-time
# model does not survive being reached by more than one person's laptop.
#
# `DATABASE_ENGINE` is read rather than inferred, and an unrecognised value
# **raises instead of falling back**. A typo — `postgresql` for `postgres` — that
# quietly reverted to SQLite would produce a container writing to a file inside
# itself: every screen works, and the data is gone on the next rebuild with
# nothing anywhere saying why.
# --------------------------------------------------------------------------

DATABASE_ENGINE = env_str("DATABASE_ENGINE", "sqlite").strip().lower()

if DATABASE_ENGINE not in ("sqlite", "postgres"):
    raise ImproperlyConfigured(
        f"DATABASE_ENGINE must be 'sqlite' or 'postgres', and is {DATABASE_ENGINE!r}."
    )

if DATABASE_ENGINE == "postgres":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env_str("POSTGRES_DB", "wms"),
            "USER": env_str("POSTGRES_USER", "wms"),
            "PASSWORD": env_str("POSTGRES_PASSWORD", ""),
            "HOST": env_str("POSTGRES_HOST", "127.0.0.1"),
            "PORT": env_str("POSTGRES_PORT", "5432"),
            # Doc 02 §11 runs three *sync* gunicorn workers, so this is three
            # connections held open, not three hundred. Reconnecting on every
            # request costs a TCP handshake plus authentication on a path the
            # picker's phone hits every three seconds.
            "CONN_MAX_AGE": env_int("DATABASE_CONN_MAX_AGE", 60),
            # The other half of `CONN_MAX_AGE`. A pooled connection that the
            # database closed underneath us — a restart, an idle timeout — is
            # otherwise handed to a view and fails the request rather than the
            # health check.
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {"connect_timeout": 5},
        }
    }
else:
    # `transaction_mode = "IMMEDIATE"` is not a tuning knob. Under Django's
    # default DEFERRED mode SQLite raises SQLITE_BUSY the instant a read lock
    # tries to upgrade to a write lock, ignoring `timeout` entirely — and every
    # position claim reads before it writes. IMMEDIATE takes the write lock at
    # BEGIN, so concurrent claims queue instead of failing.
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": env_str("DATABASE_PATH", str(BASE_DIR / "wms.sqlite3")),
            "OPTIONS": {
                "transaction_mode": "IMMEDIATE",  # Django 5.1+. Not optional.
                "timeout": 5,
                "init_command": (
                    "PRAGMA journal_mode=WAL;"
                    "PRAGMA synchronous=NORMAL;"
                    "PRAGMA foreign_keys=ON;"
                    "PRAGMA mmap_size=134217728;"
                    "PRAGMA cache_size=-20000;"
                ),
            },
        }
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------
# Auth — doc 02 §3, §5.5; doc 03 §4
# --------------------------------------------------------------------------

AUTH_USER_MODEL = "accounts.User"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_NAME = "wms_session"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = env_int("SESSION_MAX_AGE_SECONDS", 60 * 60 * 24 * 7)
SESSION_SAVE_EVERY_REQUEST = False

# --------------------------------------------------------------------------
# How long a phone stays signed in — BR-96
#
# **Not `SESSION_COOKIE_AGE`, which it used to be**, and the two answer
# different questions. A manager's session is a browser on a desk in an office
# that locks at night; a week is a reasonable outer limit for one. The picker's
# credential lives in a phone that is carried into the aisles every morning, and
# a week meant every picker was typing a password on a Monday for no reason
# anybody could name — the app knew who they were and asked anyway.
#
# Ninety days, and it **slides**: every day of use pushes it out again
# (`accounts/authentication.py`), so somebody working normally signs in once and
# then does not. It only runs out for a phone nobody has opened in three months,
# which is the case it should run out for.
#
# What still ends a session immediately, none of it weakened by the number:
# signing out, signing in anywhere else (`BR-54`), a manager deactivating the
# account (`BR-86`), and a manager resetting the password (`BR-95`).
# --------------------------------------------------------------------------

DEVICE_TOKEN_MAX_AGE_SECONDS = env_int("DEVICE_TOKEN_MAX_AGE_SECONDS", 60 * 60 * 24 * 90)

# How stale the expiry may get before a request refreshes it. **This is a write
# budget, not a security setting.** The original design refused to slide at all
# for a good reason, written on `DeviceToken.expires_at`: a write on every
# authenticated request means `/me` alone taking SQLite's single exclusive write
# lock away from the scans and claims eight pickers are making, every three
# seconds, per picker. Refreshing only once a day makes it **eight writes a
# day** for the whole warehouse, which is nothing, and costs at most one day of
# the ninety.
DEVICE_TOKEN_REFRESH_AFTER_SECONDS = env_int(
    "DEVICE_TOKEN_REFRESH_AFTER_SECONDS", 60 * 60 * 24
)

CSRF_COOKIE_NAME = "wms_csrf"
CSRF_COOKIE_HTTPONLY = False  # the SPA reads it and echoes it in X-CSRFToken
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", ["http://localhost:5173"])

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", ["http://localhost:5173"])
CORS_ALLOW_CREDENTIALS = True

# --------------------------------------------------------------------------
# REST framework — doc 04
# --------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        # The picker's phone first, the manager's browser second. Order matters
        # only for a client holding both, which happens in development when the
        # picker app is opened in a browser that still has a session cookie from
        # an earlier sign-in: the token is what that app manages, so it wins and
        # the app behaves the same there as it will on a phone.
        "apps.accounts.authentication.DeviceTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "apps.common.permissions.IsActiveAccount",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.common.errors.exception_handler",
    "UNAUTHENTICATED_USER": "django.contrib.auth.models.AnonymousUser",
    # doc 02 §5.1: JavaScript must never turn 240.00 into a float.
    "COERCE_DECIMAL_TO_STRING": True,
}

# --------------------------------------------------------------------------
# Cache
#
# **Nothing uses this today.** It backed the sign-in throttle, which was removed
# on 4 September 2026 (see `accounts/views.py`). The configuration stays because
# the table already exists in every deployed database and because the next thing
# that needs a shared counter across doc 02 §11's three gunicorn workers should
# find one here rather than reach for Redis, which doc 02 §2 rules out.
# --------------------------------------------------------------------------

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "wms_cache",
    }
}

SPECTACULAR_SETTINGS = {
    "TITLE": "WMS API",
    "VERSION": "2.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    # Two serialisers have a `source` field with different choices — a flawed
    # item's origin (BR-30) and a barcode's (BR-46). Left alone, drf-spectacular
    # breaks the tie with a generated name like `Source698Enum`, where the
    # number comes from a hash of the choices: add a value and every screen that
    # imported the old name stops compiling for no reason anybody can see.
    # Naming them keeps the generated types stable.
    #
    # `ReturnTaskReasonEnum` for the same reason: it was named after its
    # component only while a second `reason` enum (the barcode import's) stood
    # beside it, and removing the import renamed it to `ReasonEnum` under every
    # screen that used it.
    "ENUM_NAME_OVERRIDES": {
        "BarcodeSourceEnum": "apps.catalog.models.BarcodeSource.choices",
        "ReturnTaskReasonEnum": "apps.picking.models.ReturnReason.choices",
    },
}

# --------------------------------------------------------------------------
# Time and language — doc 02 §5.2, §5.7
#
# Django stores UTC because USE_TZ is on, and renders Asia/Tbilisi.
# --------------------------------------------------------------------------

LANGUAGE_CODE = "ka"
LANGUAGES = [("ka", "ქართული"), ("en", "English")]
TIME_ZONE = "Asia/Tbilisi"
USE_I18N = True
USE_TZ = True

# --------------------------------------------------------------------------
# Files — doc 02 §5.8
# --------------------------------------------------------------------------

STATIC_URL = "static/"

# Where `collectstatic` puts the admin's CSS, and it is configurable for the
# same reason `MEDIA_ROOT` is: in Docker the web container has to be able to
# read it, so it lands on a shared volume rather than inside the source tree
# that is bind-mounted from somebody's Windows checkout.
#
# **Something must always run `collectstatic`.** `django.contrib.staticfiles`
# serves files under `runserver` and nowhere else — the handler is installed by
# the `runserver` command, not by the WSGI application — so under gunicorn
# `/static/` is served by whatever sits in front, at any value of DEBUG. Missing
# it does not look like a configuration problem: `/admin/` renders as unstyled
# HTML, which reads as the admin being broken or absent rather than as a
# stylesheet 404. deploy/README.md runs it by hand; docker/api-entrypoint.sh
# runs it on every start.
STATIC_ROOT = Path(env_str("STATIC_ROOT", str(BASE_DIR / "staticfiles")))

MEDIA_ROOT = Path(env_str("MEDIA_ROOT", env_str("STORAGE_PATH", str(BASE_DIR / "media"))))
MEDIA_URL = None  # photos stream through a guarded view, never served raw

PHOTO_MAX_BYTES = 10 * 1024 * 1024
PHOTO_MAX_EDGE_PX = 1600
PHOTO_JPEG_QUALITY = 80
PHOTO_RETENTION_DAYS = env_int("PHOTO_RETENTION_DAYS", 14)  # BR-79

DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # doc 04 §9

# --------------------------------------------------------------------------
# VAT — doc 01 §"Prices, discounts, and VAT", BR-43
#
# Line amounts from 1C are VAT-inclusive; the report shows VAT separately.
# --------------------------------------------------------------------------

VAT_RATE = env_str("VAT_RATE", "0.18")

# --------------------------------------------------------------------------
# 1C integration — doc 02 §6, doc 04 §7
# --------------------------------------------------------------------------

ONEC_ADAPTER = env_str("ONEC_ADAPTER", "fake")  # "fake" | "real"
ONEC_BASE_URL = env_str("ONEC_BASE_URL", "")
ONEC_SHARED_SECRET = env_str("ONEC_SHARED_SECRET", DEV_ONEC_SECRET_PLACEHOLDER)
ONEC_TIMEOUT_SECONDS = 3

# The fake 1C keeps its order state outside the WMS database, so it behaves
# like the external system it stands in for (doc 02 §6).
FAKE_ONEC_STATE_PATH = env_str("FAKE_ONEC_STATE_PATH", str(BASE_DIR / "fake_1c.json"))

OUTBOX_STALLED_MINUTES = env_int("OUTBOX_STALLED_MINUTES", 10)
OUTBOX_ALERT_MINUTES = env_int("OUTBOX_ALERT_MINUTES", 30)

# --------------------------------------------------------------------------
# Logging — doc 02 §11, doc 04 §9
# --------------------------------------------------------------------------

# JSON by default, because the default is what a deployed machine gets and doc
# 02 §11 asks a deployed machine for structured logs. `dev.py` turns it back to
# `plain`, where a human is reading the console rather than a log query.
LOG_FORMAT = env_str("LOG_FORMAT", "json")
LOG_LEVEL = env_str("LOG_LEVEL", "INFO")
# Empty means stdout only. Set it for the cron commands, never for gunicorn —
# `config/logging.py` explains why rotating a shared file from three workers
# loses lines.
LOG_FILE = env_str("LOG_FILE", "")
LOG_RETENTION_DAYS = env_int("LOG_RETENTION_DAYS", 14)  # doc 02 §11

LOGGING = logging_config(
    fmt=LOG_FORMAT,
    level=LOG_LEVEL,
    log_file=LOG_FILE,
    retention_days=LOG_RETENTION_DAYS,
)
