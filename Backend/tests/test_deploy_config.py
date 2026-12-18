"""The deployment files. Module 10, doc 02 §11.

These are the files nobody executes until the one evening they matter, which is
this codebase's most expensive bug shape — `X_FRAME_OPTIONS` set without the
middleware that sends it, a throttle configured that never fired, a health check
that always said `degraded`. All configuration, all silent.

So the pairings that only work together are asserted here, and the cron entries
are checked against Django's actual command registry: renaming a management
command otherwise breaks a background job with no failing test and no error
until a warehouse notices something stopped happening.
"""

import re

import pytest
from django.conf import settings
from django.core.management import get_commands

DEPLOY = settings.BASE_DIR / "deploy"


def read(name: str) -> str:
    return (DEPLOY / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "name",
    [
        "README.md",
        "wms.service",
        "wms-1c.service",
        "Caddyfile",
        "crontab",
        "journald-wms.conf",
        "wms.env.example",
        "backup-offsite.sh",
    ],
)
def test_the_deployment_files_exist(name):
    """`deploy/README.md` is a table of file paths. A row pointing at nothing
    is discovered by whoever is deploying, at the worst moment."""
    assert (DEPLOY / name).is_file()


# --------------------------------------------------------------------------
# gunicorn under systemd
# --------------------------------------------------------------------------


def test_gunicorn_runs_three_sync_workers():
    """Doc 02 §11. **Sync** is the load-bearing word: async workers would let
    one process hold several SQLite write transactions at once, which is the
    one thing WAL plus `IMMEDIATE` does not protect against."""
    unit = read("wms.service")

    assert "--workers 3" in unit
    assert "--worker-class sync" in unit


def test_gunicorn_is_not_reachable_except_through_caddy():
    """Binding 0.0.0.0 would publish the app on plain HTTP alongside the HTTPS
    Caddy serves, and a browser would use whichever it was given — cookies
    marked `Secure` in `prod.py` simply would not be sent, and sign-in would
    fail in a way that looks like a password problem."""
    unit = read("wms.service")

    assert "--bind 127.0.0.1:8000" in unit
    assert "--bind 0.0.0.0" not in unit


def test_the_service_starts_with_production_settings():
    assert "DJANGO_SETTINGS_MODULE=config.settings.prod" in read("wms.service")


def test_the_service_does_not_write_a_shared_log_file():
    """Three workers rotating one file race at midnight and lose lines
    (`config/logging.py`). The API logs to stdout; journald does the rotating.

    Comments are stripped first — the unit explains *why* it sets no
    `LOG_FILE`, and matching that sentence would pass this test for the exact
    opposite reason.
    """
    directives = [
        line for line in read("wms.service").splitlines() if not line.strip().startswith("#")
    ]

    assert not [line for line in directives if "LOG_FILE" in line]


def test_the_secrets_file_is_not_inlined_into_the_unit():
    """systemd unit files are world-readable and `systemctl show` prints
    `Environment=` lines back out. The shared 1C secret and `SECRET_KEY` belong
    in a root-owned 0600 file that the unit points at."""
    unit = read("wms.service")

    assert "EnvironmentFile=/etc/wms/wms.env" in unit
    assert "SECRET_KEY=" not in unit
    assert "ONEC_SHARED_SECRET=" not in unit


# --------------------------------------------------------------------------
# Caddy
# --------------------------------------------------------------------------


def test_caddy_forwards_the_scheme_production_settings_are_configured_to_trust():
    """A pairing that is useless by halves.

    `prod.py` sets `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO",
    "https")` *and* `SECURE_SSL_REDIRECT = True`. If Caddy does not send that
    header, Django sees plain HTTP behind the proxy, redirects to HTTPS,
    receives the same request back, and redirects again — the site answers
    every request with an infinite loop.
    """
    assert "header_up X-Forwarded-Proto {scheme}" in read("Caddyfile")

    # Read as source rather than imported: `config.settings.prod` refuses to be
    # imported without a real `SECRET_KEY` in the environment, which is itself a
    # guard worth keeping. The pairing is between two configuration files, and
    # this compares them as such.
    prod_source = (settings.BASE_DIR / "config" / "settings" / "prod.py").read_text(
        encoding="utf-8"
    )

    assert 'SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")' in prod_source


def test_caddy_proxies_to_the_port_gunicorn_binds():
    """Two files, one number. They drift the first time somebody changes one."""
    unit_port = re.search(r"--bind 127\.0\.0\.1:(\d+)", read("wms.service")).group(1)

    assert f"reverse_proxy 127.0.0.1:{unit_port}" in read("Caddyfile")


def test_caddy_sends_admin_without_a_slash_to_django():
    """`/admin` is what an operator types. `/admin/*` does not match it, and
    the picker catch-all would serve a phone login instead of Django."""
    assert "path /admin /admin/*" in read("Caddyfile")


def test_the_service_creates_the_operator_account_before_it_listens():
    """Gunicorn with an empty user table is a login page that refuses every
    password. `bootstrap_admin` has to run first, and not as a documented
    interactive `createsuperuser` somebody can skip."""
    unit = read("wms.service")

    assert "manage.py bootstrap_admin" in unit
    assert unit.index("bootstrap_admin") < unit.index("ExecStart=")
    assert "createsuperuser" not in unit


def test_the_1c_endpoints_are_restricted_by_address_as_well_as_by_secret():
    """BR-66 and doc 02 §11: the shared secret is the primary control, the client's
    public IP is the second one."""
    caddy = read("Caddyfile")

    assert "path /api/1c/*" in caddy
    assert "remote_ip" in caddy


def test_both_single_page_apps_fall_back_to_their_index():
    """Module 11. Without this, a picker opening a deep link — or reopening the
    installed PWA on the screen they left it on — gets a 404 from Caddy instead
    of the app, because no file exists at `/orders/1234`."""
    caddy = read("Caddyfile")

    assert caddy.count("try_files {path}") >= 2


def test_every_placeholder_is_marked_for_the_person_deploying():
    """`deploy/README.md` tells them to `grep -rn TODO deploy/`. The example
    domain and address must actually carry the marker, or the grep comes back
    clean over a config still pointing at example.ge."""
    caddy = read("Caddyfile")

    for placeholder in ("wms.example.ge", "203.0.113.10"):
        marked = [
            line for line in caddy.splitlines() if placeholder in line and "TODO" in line
        ]
        assert marked, f"{placeholder} appears but no line marks it TODO"


# --------------------------------------------------------------------------
# cron
# --------------------------------------------------------------------------


def _cron_commands() -> set[str]:
    return set(re.findall(r"manage\.py (\S+)", read("crontab")))


def test_every_scheduled_command_still_exists():
    """The check that earns this file.

    A management command renamed in a refactor leaves the cron line pointing at
    nothing. cron mails the failure to `MAILTO=""`, so nobody hears about it,
    and the first sign is a warehouse noticing photos were never purged or 1C
    noticing nothing was reconciled — weeks later.
    """
    available = set(get_commands())

    assert _cron_commands() <= available, f"scheduled but missing: {_cron_commands() - available}"


@pytest.mark.parametrize(
    "command",
    [
        "flag_stalled_outbox",  # risk R-9
        "reconcile_orders",  # BR-65
        "purge_photos",  # BR-79
        "backup_database",  # doc 03 §11
        "clearsessions",  # Django built-in
    ],
)
def test_each_job_the_specification_names_is_scheduled(command):
    """Doc 02 §7 names five. A command that exists but is never scheduled is a
    rule that is implemented and does not run."""
    assert command in _cron_commands()


def test_the_backup_is_verified_rather_than_assumed():
    """Doc 02 §11: an untested backup is not a backup. `--verify` opens the
    snapshot and reads from it before the command reports success."""
    assert "backup_database --verify" in read("crontab")


def test_the_backup_leaves_the_machine():
    """Doc 02 §11 asks for nightly *off-box* backups. A copy on the same disk
    as the database survives exactly one kind of failure: the kind that does
    not happen."""
    crontab = read("crontab")

    assert "backup-offsite.sh" in crontab
    assert (DEPLOY / "backup-offsite.sh").is_file()


def test_the_offsite_copy_stops_at_the_first_failure():
    """Without `set -e` a failed upload still exits 0, and a nightly job that
    reports success while copying nothing is worse than no job at all."""
    assert "set -euo pipefail" in read("backup-offsite.sh")


# --------------------------------------------------------------------------
# Log retention
# --------------------------------------------------------------------------


def test_logs_are_kept_for_the_fourteen_days_the_specification_asks_for():
    """Doc 02 §11. journald does the rotating for the API; the cron jobs rotate
    their own file, which they can do safely because each runs alone."""
    assert "MaxRetentionSec=2week" in read("journald-wms.conf")
    assert settings.LOG_RETENTION_DAYS == 14


def test_the_cron_jobs_write_structured_logs_to_their_own_file():
    crontab = read("crontab")

    assert "LOG_FORMAT=json" in crontab
    assert "LOG_FILE=" in crontab


# --------------------------------------------------------------------------
# The environment file
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "DJANGO_SETTINGS_MODULE",
        "SECRET_KEY",
        "DATABASE_PATH",
        "ONEC_SHARED_SECRET",
        "ONEC_BASE_URL",
        "MEDIA_ROOT",
    ],
)
def test_the_environment_example_lists_what_the_specification_requires(name):
    """Doc 02 §11 names these by hand. A variable missing from the example is a
    variable someone silently deploys without."""
    assert re.search(rf"^{name}=", read("wms.env.example"), re.M)


def test_the_example_ships_no_secret():
    """An example file with a value in it is a value somebody deploys. Both
    secrets are deliberately blank, and `prod.py` refuses to start without a
    real `SECRET_KEY` — so the blank fails loudly rather than quietly."""
    example = read("wms.env.example")

    assert re.search(r"^SECRET_KEY=\s*$", example, re.M)
    assert re.search(r"^ONEC_SHARED_SECRET=\s*$", example, re.M)


# --------------------------------------------------------------------------
# The 1C worker — events out (BR-62, the brief's §6), barcodes in (BR-37)
# --------------------------------------------------------------------------


def test_the_1c_worker_runs_as_one_looping_process_with_production_settings():
    unit = read("wms-1c.service")
    assert "manage.py sync_1c --loop" in unit
    assert "DJANGO_SETTINGS_MODULE=config.settings.prod" in unit
    assert "EnvironmentFile=/etc/wms/wms.env" in unit
    assert "Restart=always" in unit


def test_the_1c_worker_starts_after_the_api_has_migrated():
    assert re.search(r"^After=.*\bwms\.service\b", read("wms-1c.service"), re.M)


def test_the_command_the_1c_worker_runs_exists():
    from django.core.management import get_commands

    assert "sync_1c" in get_commands()
