"""Settings and deployment configuration. Doc 02 §3.1, §3.2, §11.

`config.settings.prod` is never imported by the rest of the suite, which runs on
`dev`. Without something here it sits at zero coverage and a typo in it surfaces
for the first time during a deployment.
"""

import importlib
import os
from contextlib import contextmanager

import pytest
from django.conf import settings

# The module, not the names in it. `_production` reloads it, and `reload`
# updates the module object in place — so an attribute read through it is
# current, where a name imported directly would be whatever it was at collection.
from config.settings import base

#: What a correctly configured production machine has in its environment.
#:
#: `ONEC_ADAPTER` is `fake` rather than `real` on purpose: doc 02 §6 makes the
#: fake the mitigation for risks R-1 and R-2, so deploying on it is a supported
#: state. What production refuses is leaving the choice unmade, and this dict is
#: what each test below overrides one key of to prove a guard fires.
PROD_ENVIRONMENT = {
    "SECRET_KEY": "x" * 64,
    "ONEC_SHARED_SECRET": "a-secret-shared-with-1c",
    "ONEC_ADAPTER": "fake",
    "ONEC_BASE_URL": "",
    # Named here rather than only in the tests that override it, so `_production`
    # knows to put it back. A test that switched the engine and left it set would
    # hand every later test a settings module pointed at a PostgreSQL that is not
    # running, and the failures would name anything but the cause.
    "DATABASE_ENGINE": "sqlite",
    "POSTGRES_PASSWORD": "",
}


@contextmanager
def _production(**overrides):
    """Boot the production settings chain against a given environment.

    `base` computes its values from the environment at import time and `prod`
    imports them, so both have to be reloaded — reloading `prod` alone would
    keep whatever `base` resolved when Django first started. Everything is put
    back afterwards, including when a guard raises, so one test's environment
    cannot leak into the next.

    An override of `""` is how a variable is made to look **unset**. Popping it
    would be the obvious way and is not reliable: `base` calls `load_dotenv`,
    which fills in anything absent from `os.environ`, so a `.env` on a
    developer's machine would quietly put the value back and the test would pass
    for the wrong reason.
    """
    values = {**PROD_ENVIRONMENT, **overrides}
    previous = {name: os.environ.get(name) for name in values}

    def restore(state):
        for name, value in state.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    try:
        restore(values)
        importlib.reload(importlib.import_module("config.settings.base"))
        yield importlib.reload(importlib.import_module("config.settings.prod"))
    finally:
        restore(previous)
        importlib.reload(importlib.import_module("config.settings.base"))


@pytest.fixture
def prod_settings():
    """Production the way a correctly configured machine starts it."""
    with _production() as prod:
        yield prod


def test_x_frame_options_has_the_middleware_that_sends_it():
    """`X_FRAME_OPTIONS` names the header value; only the middleware emits it.

    Setting one without the other is silent: the setting looks present in
    `prod.py`, the header never reaches the browser, and nothing complains.
    """
    assert "django.middleware.clickjacking.XFrameOptionsMiddleware" in settings.MIDDLEWARE


def test_production_settings_import_cleanly(prod_settings):
    prod = prod_settings

    assert prod.DEBUG is False
    # Doc 02 §11: Caddy terminates TLS and forwards the original scheme.
    assert prod.SESSION_COOKIE_SECURE is True
    assert prod.CSRF_COOKIE_SECURE is True
    assert prod.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
    assert prod.X_FRAME_OPTIONS == "DENY"


def test_production_keeps_the_sqlite_settings_the_concurrency_rules_depend_on(prod_settings):
    """Doc 02 §3.1: IMMEDIATE is not a tuning knob, and prod must not lose it.

    Still the default engine, and still the one the 932-test suite runs on, so
    losing these would go unnoticed until two pickers claimed at once.
    """
    assert prod_settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
    options = prod_settings.DATABASES["default"]["OPTIONS"]

    assert options["transaction_mode"] == "IMMEDIATE"
    assert "journal_mode=WAL" in options["init_command"]
    assert "foreign_keys=ON" in options["init_command"]


def test_postgres_is_chosen_by_naming_it_and_carries_no_sqlite_pragmas():
    """The other engine, which the Docker stack runs.

    `transaction_mode` and the PRAGMAs are SQLite's and must not be carried
    over: `django.db.backends.postgresql` passes `OPTIONS` straight to psycopg
    as connection keywords, so a stray `init_command` there is not ignored —
    it is a `TypeError` at the first connection, on a machine that has just
    been deployed.
    """
    with _production(DATABASE_ENGINE="postgres", POSTGRES_PASSWORD="s3cret") as prod:
        default = prod.DATABASES["default"]

        assert default["ENGINE"] == "django.db.backends.postgresql"
        assert default["PASSWORD"] == "s3cret"
        assert "transaction_mode" not in default["OPTIONS"]
        assert "init_command" not in default["OPTIONS"]
        # A pooled connection the server closed underneath us is otherwise
        # handed to a view and fails the request rather than the health check.
        assert default["CONN_HEALTH_CHECKS"] is True


def test_an_unrecognised_database_engine_refuses_to_boot():
    """The failure this prevents is the quiet one.

    `postgresql` for `postgres` is the obvious typo, and falling back to SQLite
    would give a container that works perfectly while writing to a file inside
    itself — losing everything on the next rebuild, with nothing anywhere
    saying why.
    """
    from django.core.exceptions import ImproperlyConfigured

    with pytest.raises(ImproperlyConfigured, match="DATABASE_ENGINE"):
        with _production(DATABASE_ENGINE="postgresql"):
            pass


def test_money_never_reaches_javascript_as_a_float():
    """Doc 02 §5.1."""
    assert settings.REST_FRAMEWORK["COERCE_DECIMAL_TO_STRING"] is True


def test_time_is_stored_utc_and_rendered_tbilisi():
    """Doc 02 §5.2: BR-50 grouping is wrong if either of these drifts."""
    assert settings.USE_TZ is True
    assert settings.TIME_ZONE == "Asia/Tbilisi"


def test_production_refuses_to_start_with_the_development_secret_key():
    """Sessions, CSRF tokens, and reset links all derive from this key.

    Booting with the placeholder would make every one of them forgeable, and
    nothing would look wrong. Import time is the last cheap moment to catch it.
    """
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        with _production(SECRET_KEY=base.DEV_SECRET_KEY_PLACEHOLDER):
            pass


@pytest.mark.parametrize("value", ["", "dev-1c-secret"])
def test_production_refuses_to_start_with_the_development_1c_secret(value):
    """BR-66: this secret is the whole of the authentication on `/1c/*`.

    The placeholder is committed to this repository, so a machine booting with
    it leaves those routes open to anyone who has read the source — able to
    create, rewrite, or delete any order, and to read every open order and
    customer name off the outbox. Caddy's IP restriction is a second layer on a
    different machine, not this one.
    """
    with pytest.raises(RuntimeError, match="ONEC_SHARED_SECRET"):
        with _production(ONEC_SHARED_SECRET=value):
            pass


def test_the_placeholders_the_guards_compare_against_are_the_ones_handed_out():
    """The guards match on a string, so it has to be the same string.

    Both are named in `base.py` and imported by `prod.py` for exactly this
    reason. Spelled out separately in each file they drift the first time one is
    edited — and a guard that has silently stopped matching still reads as
    protection while protecting nothing. This is what catches that: it asserts
    the value `base` hands out when the variable is unset **is** the value
    `prod` refuses.
    """
    previous = {name: os.environ.get(name) for name in ("SECRET_KEY", "ONEC_SHARED_SECRET")}
    try:
        os.environ["SECRET_KEY"] = ""
        os.environ["SESSION_SECRET"] = ""
        os.environ["ONEC_SHARED_SECRET"] = ""
        reloaded = importlib.reload(importlib.import_module("config.settings.base"))

        assert reloaded.SECRET_KEY == reloaded.DEV_SECRET_KEY_PLACEHOLDER
        assert reloaded.ONEC_SHARED_SECRET == reloaded.DEV_ONEC_SECRET_PLACEHOLDER
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        os.environ.pop("SESSION_SECRET", None)
        importlib.reload(importlib.import_module("config.settings.base"))


def test_production_refuses_to_start_without_choosing_a_1c_adapter():
    """`base` defaults to the fake, and the fake invents stock levels.

    `FakeOneCClient.get_stock` answers with a hash of the product key — stable,
    plausible, and completely made up. A machine that never had `ONEC_ADAPTER`
    set shows managers invented numbers that look live, which is the one thing
    BR-82 promises they are not.

    Choosing `fake` deliberately stays allowed: doc 02 §6 makes it the
    mitigation for risks R-1 and R-2, so it is how the warehouse runs while
    the client's 1C side is still being built. What production refuses is the choice
    never being made.
    """
    with pytest.raises(RuntimeError, match="ONEC_ADAPTER"):
        with _production(ONEC_ADAPTER=""):
            pass

    with pytest.raises(RuntimeError, match="ONEC_ADAPTER"):
        with _production(ONEC_ADAPTER="Real"):  # not a value the factory reads
            pass


def test_production_accepts_the_fake_adapter_when_it_is_chosen_on_purpose():
    """The guard is about the choice being made, not about which one it is."""
    with _production(ONEC_ADAPTER="fake") as prod:
        assert prod.ONEC_ADAPTER == "fake"


def test_production_refuses_a_real_adapter_with_nowhere_to_call():
    """Not a configuration that degrades: every stock lookup answers
    ONEC_UNAVAILABLE, for a reason no log line names."""
    with pytest.raises(RuntimeError, match="ONEC_BASE_URL"):
        with _production(ONEC_ADAPTER="real", ONEC_BASE_URL=""):
            pass

    with _production(ONEC_ADAPTER="real", ONEC_BASE_URL="https://1c.example.com/wms") as prod:
        assert prod.ONEC_ADAPTER == "real"



def test_production_declines_hsts_preload_deliberately(prod_settings):
    """Preload is submitted to browser vendors and is hard to reverse, so it is
    a decision for whoever owns the domain rather than a default."""
    assert prod_settings.SECURE_HSTS_PRELOAD is False
    assert prod_settings.SECURE_HSTS_SECONDS >= 60 * 60 * 24 * 365
    assert prod_settings.SECURE_HSTS_INCLUDE_SUBDOMAINS is True


# --------------------------------------------------------------------------
# Module 10 — logging, and reaching the server from a phone
# --------------------------------------------------------------------------


def _dev_settings(names: list[str], **environment: str) -> dict:
    """Re-import the settings chain with `environment` applied, and return a
    **snapshot** of `names` — never the module.

    Two traps, both hit while writing this:

    `base` and `dev` both read the environment at import time, so both have to
    be reloaded. Reloading `dev` alone keeps whatever `base` resolved when
    Django first started.

    And the value has to be copied out before the environment is put back.
    `importlib.reload` mutates the one shared module object, so a test holding
    a reference to `config.settings.dev` sees its attributes revert underneath
    it the moment cleanup runs — the assertion then reads the restored value
    and the test fails while the code is correct.
    """
    previous = {key: os.environ.get(key) for key in environment}
    try:
        os.environ.update(environment)
        importlib.reload(importlib.import_module("config.settings.base"))
        dev = importlib.reload(importlib.import_module("config.settings.dev"))
        return {name: getattr(dev, name) for name in names}
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        importlib.reload(importlib.import_module("config.settings.base"))
        importlib.reload(importlib.import_module("config.settings.dev"))


def test_production_logs_json_by_default():
    """Doc 02 §11. `base` defaults to JSON because the default is what a
    deployed machine gets, and a deployed machine is the one being queried."""
    from config.settings import base

    assert base.LOGGING["handlers"]["console"]["formatter"] == "json"


def test_development_logs_plain_text_by_default():
    """A human reads this console. JSON here would be a worse experience for
    the only person who ever sees it."""
    assert settings.LOGGING["handlers"]["console"]["formatter"] == "plain"


def test_nothing_writes_a_shared_log_file_by_default():
    """`config/logging.py`: three gunicorn workers rotating one file race at
    midnight and lose lines. Rotation belongs to journald for the API and to
    the cron commands for themselves."""
    assert "file" not in settings.LOGGING["handlers"]


def test_the_phone_test_origins_come_from_the_environment_not_this_file():
    """Module 10's LAN step, and a bug this file used to have.

    `dev.py` hard-coded these as plain lists, which silently overrode the
    env-driven values in `base.py`. So setting the documented
    `CORS_ALLOWED_ORIGINS` did nothing in development — the one environment
    where testing on a real phone in a real aisle (doc 02 §3.5) actually
    happens — and the only way through was editing a settings file.
    """
    lan = "http://192.168.1.50:3000"
    dev = _dev_settings(
        ["CORS_ALLOWED_ORIGINS", "CSRF_TRUSTED_ORIGINS"],
        CORS_ALLOWED_ORIGINS=lan,
        CSRF_TRUSTED_ORIGINS=lan,
    )

    assert dev["CORS_ALLOWED_ORIGINS"] == [lan]
    assert dev["CSRF_TRUSTED_ORIGINS"] == [lan]


def test_development_still_falls_back_to_the_frontend_dev_servers():
    """The fix must not cost the zero-configuration default: `uv run manage.py
    runserver` with no `.env` still has to talk to both Next.js dev servers —
    picker on 3000, manager on 3001."""
    dev = _dev_settings(
        ["CORS_ALLOWED_ORIGINS"], CORS_ALLOWED_ORIGINS="", CSRF_TRUSTED_ORIGINS=""
    )

    assert "http://localhost:3000" in dev["CORS_ALLOWED_ORIGINS"]
    assert "http://localhost:3001" in dev["CORS_ALLOWED_ORIGINS"]
