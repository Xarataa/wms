# WMS — backend

Python 3.13 · Django 5.2 · Django REST Framework · uv · SQLite (PostgreSQL later)

Built to [`../Docs/`](../Docs). Every business rule carries a `BR-nn` identifier
from [`01-business-process.md`](../Docs/01-business-process.md), and the code
cites the rule it implements. **Business rules live in `services.py` and nowhere
else** — views parse, authorise, call one service function, and serialise.

---

## Running it

```bash
uv sync
```

```bash
uv run manage.py migrate
```

```bash
uv run manage.py bootstrap_admin
```

```bash
uv run manage.py seed --with-catalog
```

```bash
uv run manage.py runserver
```

`bootstrap_admin` creates the account nothing inside the app can create.
**BR-67 allows no self-registration**: accounts are made by a manager, from the
manager app, which requires already being signed in as a manager — so on an
empty database that is a closed loop, and the login screen refuses every
password because there is no password in existence. It makes one manager,
`admin` / `change-me-2026`, who is also the Django superuser so `/admin/` opens. It
never touches an existing account's password, so it is safe on every start
rather than only the first.

The seed creates one manager (`lasha`) and eight pickers — three oils, five parts
— all with the password `change-me-2026` and `must_change_password` set. Pass
`--password` to change it.

`--with-catalog` loads the fake 1C product catalog and asks the fake 1C for
every product's barcodes, through the same call production makes, so there is
something to scan.

Copy [`.env.example`](.env.example) to `.env` to change any of it. `manage.py`
defaults to `config.settings.dev`; production uses `config.settings.prod`.

### SQLite or PostgreSQL

`DATABASE_ENGINE` picks, and it defaults to **SQLite** — which is what these
commands and the test suite use. Doc 02 §10 requires the concurrency tests to
keep hitting a real SQLite file, because that is where the BR-01 and BR-40
arguments were settled, and doc 02 §3.1's `transaction_mode = IMMEDIATE` is what
makes concurrent claims queue rather than fail there.

**PostgreSQL** is what the Docker stack and any shared machine run, because
SQLite's single writer does not survive being reached from more than one place.
Set `DATABASE_ENGINE=postgres` and the `POSTGRES_*` variables in
[`.env.example`](.env.example). An unrecognised value refuses to start rather
than falling back, because `postgresql` for `postgres` quietly reverting to
SQLite is a server that works perfectly and loses everything on the next
rebuild.

The rules do not change with the engine, and none of them were resting on
SQLite's locking: BR-01 is a conditional `UPDATE ... WHERE status = 'vacant'`
that counts affected rows, and BR-02 is a partial unique index. The one place
that needed a real lock added is the scan counter in `picking/services.py`,
which reads `qty_picked`, compares it against BR-40, and writes it back — see
the comment there. `backup_database` switches to `pg_dump` by itself.

## Demonstrating it without 1C

`FakeOneCClient` is a deliverable, not test scaffolding: **the whole system runs
end to end with no 1C access at all** (doc 02 §6, risks R-1 and R-2). Its order
state lives in `fake_1c.json`, outside the database, so it behaves like the
external system it stands in for — and it drives orders through the **real
webhook**, signature and idempotency key included.

```bash
uv run manage.py fake_1c new --count 5
```

```bash
uv run manage.py fake_1c update 81301
```

```bash
uv run manage.py fake_1c delete 81301
```

`update` adds a line, raises a quantity, or drops one, then sends the **full**
order back (BR-81) so the diff in `apps/orders/services.py` runs for real.
`delete` sends the explicit deletion event BR-63 requires. `reset` clears the
fake's state; `list` shows what it currently holds.

## Tests

```bash
uv run pytest
```

Doc 02 §10 makes the rule-named tests the acceptance evidence: **a rule with no
test is not implemented**. `tests/test_concurrency.py` runs threads against a
real SQLite **file** — never `:memory:`, which does not reproduce the locking
behaviour the whole SQLite argument rests on.

```bash
uv run ruff check apps config tests manage.py
```

## Layout

```
config/settings/     base · dev · prod
config/logging.py    the JSON formatter and the LOGGING builder
deploy/              systemd · Caddy · cron · journald · backups
apps/
  common/            errors, permissions, audit, money, time, ETag
  accounts/          users, sessions, shifts, KPI
  catalog/           articles, departments, the barcodes held from 1C, export
  orders/            intake, the full-order diff, order lists, reservations
  picking/           claim, scan, discrepancies, return-to-shelf
  returns/           good returns, flawed goods, write-off, photo purge
  reports/           the manager's report, and the manager screens
  integration/       OneCClient (fake + real), webhook, outbox delivery, barcode fetch, reconcile
  notifications/     fan-out to clocked-in pickers and to managers
```

Each app is `models.py` (data and constraints) · `services.py` (**the rules**) ·
`serializers.py` (shape, not policy) · `views.py` (thin).

## Background jobs

cron runs management commands — no Celery, no Redis, no broker (doc 02 §7).
Every one is idempotent and safe to run twice. The one exception to cron is
`sync_1c`, which runs as its own long-lived process because events should reach
1C within seconds; **only one may run at a time**, or 1C receives a batch twice.

| Command | Schedule | Rule |
|---|---|---|
| `sync_1c --loop` | always, one process (`deploy/wms-1c.service`) | BR-37, BR-62 — sends events to 1C, reads barcodes from it |
| `flag_stalled_outbox` | every minute | risk R-9 |
| `reconcile_orders` | every 30 min | BR-65 |
| `purge_photos` | daily 03:00 | BR-79 |
| `backup_database` | daily 02:00 | doc 03 §11 |
| `clearsessions` | hourly | Django built-in |

```bash
uv run manage.py backup_database --verify
```

`--verify` opens the snapshot and reads from it before reporting success. Doc 02
§11: *an untested backup is not a backup.* The restore drill has been run; the
steps are in [`deploy/README.md`](deploy/README.md).

The schedules themselves live in [`deploy/crontab`](deploy/crontab), and
`tests/test_deploy_config.py` checks every scheduled name against Django's
command registry — renaming a command otherwise breaks a background job with
nothing failing and nobody told.

## Logs

Structured JSON, one object per line (doc 02 §11). Development prints plain text
instead, because a human is reading that console.

```bash
LOG_FORMAT=json uv run manage.py runserver
```

`extra=` becomes JSON fields rather than words in a sentence, so `orderId` is
something you can query:

```json
{"time": "2026-08-22T10:08:31+00:00", "level": "INFO", "logger": "apps.orders",
 "message": "order intake finished", "pid": 36872, "orderId": 81301}
```

**Rotation is deliberately not done in Python.** Doc 02 §11 asks for 14 days and
runs three gunicorn workers; a `TimedRotatingFileHandler` in each of them races
to rename the same file at midnight and loses lines. So the API logs to stdout
and journald keeps the 14 days, while the cron commands — each a single
process — set `LOG_FILE` and rotate their own. [`config/logging.py`](config/logging.py)
carries the full reasoning.

## Admin

`/admin/` is registered **read-only** for every model but one. Business rules
live in `services.py`, and the admin writes straight to the ORM — so an editable
admin is a second way into the database that skips BR-02's one-position lock,
BR-58's box expansion, the append-only audit log, and the outbox event 1C is
waiting for. It is an inspection window, not a repair tool; repairs go through
the API.

**Accounts are the exception**, because they are the one thing the read-only
rule made unreachable: see `bootstrap_admin` above for the loop. The account
pages add, edit, deactivate and issue temporary passwords — and they do it by
calling the same functions in `accounts/services.py` that the manager screen
calls, never by touching the ORM. Argon2, BR-14's team rule,
`must_change_password`, BR-54's revocation and the audit row all happen because
the service does them. BR-86 still holds: there is no delete button, because an
account that is deleted rather than closed orphans every audit entry naming it.

`tests/test_admin_readonly.py` enforces both halves — the ban, and the exact
shape of the exception.

Django's own `Group` model is unregistered rather than shown: BR-67 allows two
roles and no third tier, so a group granting `orders.change_order` would look
like it did something and do nothing.

## Deploying

Everything the VM needs is in [`deploy/`](deploy/) — systemd unit, Caddyfile,
crontab, journald retention, environment template, and the off-box backup
script — with a runbook in [`deploy/README.md`](deploy/README.md) covering first
install, later deploys, restoring from backup, and reaching the server from a
phone on the same Wi-Fi.

## Things worth knowing before you change anything

- **`transaction_mode: "IMMEDIATE"` is not a tuning knob.** Without it, two
  pickers claiming positions in the same moment produce `database is locked`
  errors that no timeout can fix (doc 02 §3.1).
- **Never `select_for_update()`.** It is a silent no-op on SQLite, so the code
  would read as though it locks while racing freely, and the defect would appear
  only after the PostgreSQL move. `claim_position` uses a conditional `UPDATE`
  and counts affected rows instead. A test enforces this.
- **Money is `DecimalField(14, 4)`, never `FloatField`**, and DRF renders it as
  a string. A test enforces both.
- **The audit log is append-only**, and `queryset.update()` / `queryset.delete()`
  bypass the model methods that make it so. Never touch that table through a
  queryset.
- **1C is never told a box was involved** (BR-58). Multipliers are expanded
  before an event reaches the outbox.

## Known deviations from the docs

- **Money on the wire — settled 22 August 2026.** Quoted decimal strings
  (`"150.0000"`), never JSON numbers and never E4 integers. Docs 04 and 05 have
  been updated to match; the `unitPriceE4` / `netE4` names in Revision 1 are
  gone. Frontends must parse with a decimal library at the render boundary —
  `parseFloat` is a silent bug.
- **PDF export** returns `501` until WeasyPrint and its GTK libraries are
  installed; the JSON and `.xlsx` outputs do not depend on it.
- **Push delivery** writes `Notification` rows and stops there. `firebase-admin`
  is wired at deploy time (M8); until then the clients' 3-second poll carries
  everything.
- **`apps/notifications/`** is not in doc 02 §4's layout, which lists no home for
  the `Notification` and `PushSubscription` models doc 03 §9 defines.
