# WMS: technical specification

**Revision 3** · 25 August 2026
**Derives from:** [`01-business-process.md`](01-business-process.md) Revision 7
**Companions:** [`03-database-schema.md`](03-database-schema.md) ·
[`04-api-specification.md`](04-api-specification.md) ·
[`05-frontend-specification.md`](05-frontend-specification.md)

Every `BR-nn` rule and `D-nn` decision lives in document 01. This document never restates
business logic. It describes how to build it.

> **Revision 2 changes the backend stack** from Node and Fastify to **Python, Django, and
> Django REST Framework**, with **uv** for dependencies. The database stays SQLite, with a
> planned move to PostgreSQL. Three consequences follow, and each one matters: Django 5.1
> becomes a hard minimum, server-sent events give way to polling, and background jobs move
> from in-process timers to cron.

---

## 1. Scope

Build a warehouse picking and verification system for the client: an Android-first picker
application, a desktop manager application, a backend, and a two-way integration with 1C.

**In scope:** every flow, rule, and screen in document 01.
**Out of scope:** the out-of-scope list in document 01, and all 1C-side development.

---

## 2. Architecture

```
┌────────────────────────────┐        ┌────────────────────────────┐
│  PICKER APP (Android)      │        │  MANAGER APP (desktop web) │
│  React + TypeScript, PWA   │        │  React + TypeScript        │
│  camera scanning, FCM push │        │  polls every 3 s           │
└─────────────┬──────────────┘        └─────────────┬──────────────┘
              │            HTTPS / JSON                            │
              └──────────────────────┬─────────────────────────────┘
                                     ▼
        ┌────────────────────────────────────────────────────┐
        │  BACKEND: Python 3.13 + Django 5.1 + DRF           │
        │  ┌──────────────────────────────────────────────┐  │
        │  │ API layer: DRF viewsets, serializers,        │  │
        │  │            permission classes                 │  │
        │  ├──────────────────────────────────────────────┤  │
        │  │ services.py  ← BUSINESS RULES ONLY HERE      │  │
        │  │  picking · orders · catalog · barcodes       │  │
        │  │  returns · discrepancies · reports           │  │
        │  ├──────────────────────────────────────────────┤  │
        │  │ integration/  OneCClient: base + fake + real │  │
        │  ├──────────────────────────────────────────────┤  │
        │  │ models.py  Django ORM + constraints          │  │
        │  └──────────────────────────────────────────────┘  │
        │  gunicorn (WSGI) · cron → management commands      │
        └───────────┬─────────────────────────┬──────────────┘
                    │                         │
              ┌─────▼──────┐          ┌───────▼────────┐
              │  SQLite    │          │  media/        │
              │  WAL mode  │          │  photos        │
              │  → Postgres│          │                │
              └────────────┘          └────────────────┘
                    ▲                         ▲
                    │  webhooks in            │  WMS sends events
              ┌─────┴─────────────────────────┴────────┐
              │  1C 8.3  (the client's own developers)        │
              └────────────────────────────────────────┘
```

**One process, one machine.** No horizontal scaling, no message broker, no cache layer. With
8 pickers and 2 managers, anything more costs effort and buys nothing.

---

## 3. Stack

| Layer | Choice | Reason |
|---|---|---|
| **Language** | Python 3.13 | |
| **Framework** | **Django 5.1 or later** | 5.1 is a **hard minimum**. See [3.1](#31-django-51-is-a-hard-minimum). |
| **API** | Django REST Framework | Serializers, viewsets, and permission classes map directly onto the guards in document 04. |
| **Dependencies** | **uv** | `pyproject.toml` plus a committed `uv.lock`. Every command runs through `uv run`. |
| **Database** | SQLite now, **PostgreSQL later** | See [3.2](#32-sqlite-now-postgresql-later). |
| **Server** | gunicorn, WSGI, sync workers | No ASGI, because polling replaces server-sent events. |
| **Auth** | Django sessions, cookie-based, Argon2 hashing | Sessions revoke instantly, which `BR-54` and `BR-86` need. Add `argon2-cffi`. |
| **Live updates** | **Polling every 3 seconds** | See [3.3](#33-polling-instead-of-server-sent-events). |
| **Push** | `firebase-admin` | FCM web push to installed PWAs, for pickers and managers (`BR-35`, `BR-76`). |
| **Background jobs** | cron calling `manage.py` commands | No Celery, no Redis, no broker. See [section 7](#7-background-jobs). |
| **Spreadsheets** | `openpyxl` | Writes reports and the catalogue export. |
| **PDF** | WeasyPrint | Renders the print report template to PDF (`BR-43`). |
| **API schema** | `drf-spectacular` | Emits OpenAPI, which generates the frontend's TypeScript types. See [3.4](#34-keeping-frontend-types-honest). |
| **Testing** | pytest, pytest-django, Playwright | Unit, API, end to end. |
| **Frontend** | React 19 + Vite + TypeScript | Unchanged. Document 05 covers it. |

### 3.1 Django 5.1 is a hard minimum

Django 5.1 added two SQLite options this system depends on:

```python
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "wms.sqlite3",
        "OPTIONS": {
            "transaction_mode": "IMMEDIATE",   # Django 5.1+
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
```

**`transaction_mode: "IMMEDIATE"` is not a tuning knob. Without it, the system breaks under
ordinary use.**

SQLite ignores `busy_timeout` when a `DEFERRED` transaction tries to upgrade a read lock into
a write lock. It raises `SQLITE_BUSY` at once, however generous the timeout. Django's default
mode is `DEFERRED`, and every position claim reads before it writes. On a default
configuration, two pickers claiming positions in the same moment produce `database is locked`
errors that no timeout setting can fix.

`IMMEDIATE` takes the write lock when the transaction opens, so concurrent writers queue and
respect the timeout instead of failing.

WAL mode lets readers proceed while a write is in flight. `foreign_keys=ON` matters because
SQLite disables foreign keys by default, once per connection.

### 3.2 SQLite now, PostgreSQL later

SQLite suits this scale, and the move to PostgreSQL should stay a settings change. That only
holds if the code avoids anything SQLite-specific from the first commit.

**Rules that keep the port cheap:**

| Rule | Reason |
|---|---|
| Express every constraint through `UniqueConstraint` and `CheckConstraint` | Both databases generate them from the same model code. |
| **Never use `select_for_update()`** | It is a silent no-op on SQLite. Code would read as though it locks rows while racing freely, and the defect would appear only after the PostgreSQL move. Use the pattern in [section 8](#8-concurrency). |
| Use `DecimalField`, never `FloatField` | Exact on PostgreSQL, and correct through Django's converters on SQLite. |
| Keep raw SQL out of everything except migrations | Raw SQL is a porting cost. |
| Avoid `distinct(*fields)` | PostgreSQL only. |
| Set `USE_TZ = True` | Both databases then store UTC. |

**Two things SQLite gives up under Django:**

- **`STRICT` tables are unavailable.** Django's schema editor rebuilds SQLite tables during
  many migrations and would not preserve the keyword, so the database does not enforce column
  types. Compensate with a `CheckConstraint` on every enumerated field, and call `full_clean()`
  in service code. PostgreSQL restores real type enforcement later.
- **Full-text search over Georgian product names.** SQLite FTS5 needs raw SQL and trigger
  maintenance that Django migrations can disturb. Use `icontains`, which is fine across a few
  thousand products, and adopt PostgreSQL full-text search after the move.

**Move to PostgreSQL when** concurrent users pass roughly 50, a second application server
becomes necessary, or reporting starts competing with picking. None are close.

### 3.3 Polling instead of server-sent events

Revision 1 specified server-sent events. Django serves those only under ASGI, which means
Daphne or Uvicorn, async views, and a more complicated deployment.

**At this scale, polling is the better trade.** Ten users refreshing every 3 seconds produce
about 3.3 requests per second, each an indexed read of a few rows. That is nothing, and it
buys plain WSGI under gunicorn, no async code, no long-lived connections through the proxy,
and automatic recovery whenever a phone's network drops.

| Screen | Interval |
|---|---|
| Picker order list | 3 s in the foreground, paused when hidden |
| Picker lock banner (`GET /me`) | 3 s |
| Manager dashboard | 3 s |
| Manager queues and registers | 10 s |

Every polled endpoint supports `ETag` and answers `304 Not Modified` when nothing changed, so
the common case costs almost nothing.

### 3.4 Keeping frontend types honest

Revision 1 generated TypeScript types from Zod schemas. Python removes that option, but not
the property it protected: **a field renamed on the server must break the frontend build
rather than fail silently at runtime.**

`drf-spectacular` emits an OpenAPI document from the DRF serializers, and `openapi-typescript`
turns it into TypeScript. Commit the generated file, and fail CI when regenerating produces a
diff.

### 3.5 Scanning: start with a PWA, keep a native fallback

Build the picker app as an **installable PWA**: camera access, FCM push, and full screen, at a
fraction of the cost of a native app.

**The risk is real.** Reading EAN-13 from a **curved bottle** under warehouse lighting is
harder than reading a QR code, and browser scanning runs slower than native ML Kit. Test this
**on real bottles, on the actual phone model, in the actual aisle, during week 2**, rather
than discovering it at launch.

**The fallback:** wrap the same React app in Capacitor and swap in the ML Kit scanner plugin.
The UI, the state, and the API layer stay untouched. This is why the scanner sits behind one
`ScannerProvider` interface from the first commit.

---

## 4. Repository layout

```
wms/
├── Docs/
├── Backend/
│   ├── pyproject.toml            uv
│   ├── uv.lock                   committed
│   ├── manage.py
│   ├── config/
│   │   ├── settings/             base.py · dev.py · prod.py
│   │   ├── urls.py
│   │   └── wsgi.py
│   ├── apps/
│   │   ├── accounts/             users, sessions, shifts
│   │   ├── catalog/              products, brands, departments, barcodes, import
│   │   ├── orders/               orders, positions, intake, diffing
│   │   ├── picking/              claim, scan, discrepancies
│   │   ├── returns/              good returns, flawed items, write-off
│   │   ├── reports/
│   │   ├── integration/          OneCClient, webhooks, outbox
│   │   └── common/               audit, permissions, errors, money, time
│   ├── media/photos/
│   └── tests/
└── Frontend/
    ├── picker/                   PWA
    ├── manager/
    └── shared/                   generated API types, i18n, formatting
```

Every app follows one internal shape:

```
apps/picking/
├── models.py         Django models and constraints
├── services.py       ← BUSINESS RULES LIVE HERE, AND NOWHERE ELSE
├── serializers.py    DRF request and response shapes
├── views.py          thin: authorize, call one service, serialize
├── permissions.py
└── tests/
```

**One rule holds the design together: business rules live in `services.py` and nowhere else.**
Views parse, authorize, call a single service function, and serialize the result. Models hold
data and constraints, not decisions. Serializers validate shape, not policy. This is what
keeps 83 rules auditable, and what stops rule logic scattering into places nobody thinks to
look.

---

## 5. Conventions

### 5.1 Money

`DecimalField(max_digits=14, decimal_places=4)`, because 1C sends unit prices such as
`150.0000`.

**Never `FloatField`.** Set `COERCE_DECIMAL_TO_STRING = True` in DRF so JavaScript never turns
`240.00` into a float and loses precision.

### 5.2 Time

`USE_TZ = True`, `TIME_ZONE = "Asia/Tbilisi"`. Django stores UTC and renders Tbilisi time.

**"Same day" for order grouping (`BR-50`) means the Tbilisi calendar day.** Compute that date
once when the order arrives and store it on the order. Deriving it later from a UTC timestamp
puts an order placed at 02:00 Tbilisi into the wrong day.

### 5.3 Errors

DRF's default error shapes vary by exception type. Replace them with one envelope through a
custom exception handler:

```json
{ "error": { "code": "POSITION_ALREADY_HELD",
             "message": "This position is being collected by Marco Rossi.",
             "messageKa": "ამ პოზიციას აგროვებს Marco Rossi.",
             "details": { "holderName": "Marco Rossi" } } }
```

Define one `WmsError` exception carrying `code`, both messages, and `details`. The handler
converts it into this shape. **Never show a raw server message to a picker.**

Both languages come from the server for domain errors, because only the server knows the
interpolated value: the holder's name, the excess quantity, the number of units to re-shelve.

| HTTP | Meaning |
|---|---|
| 400 | Validation failure |
| 401 | Not authenticated |
| 403 | Authenticated but not permitted, **including "not clocked in"** (`BR-70`) |
| 404 | Not found |
| 409 | **Business-rule conflict**: position held, over-quantity, duplicate product |
| 422 | Well-formed but unprocessable, such as an unknown barcode |
| 503 | 1C unreachable, stock lookup only |

409 carries the weight. Every lost claim race and every rejected scan is a 409 with a specific
code the frontend maps to a specific red state.

### 5.4 Permissions

DRF permission classes, declared on the viewset, never scattered through view bodies:

| Class | Applies to |
|---|---|
| `IsAuthenticated` | Everything except sign-in |
| `IsManager` | All manager endpoints, and everything showing money (`BR-33`) |
| `IsPicker` | Picking and returns |
| `IsClockedIn` | **Every picker action, including reading the order list** (`BR-70`) |
| `IsActiveAccount` | Rejects deactivated accounts (`BR-86`) |

### 5.5 Sessions and the one-device rule

`BR-54` allows one signed-in device per person. Django keys sessions by session key rather
than by user, so this needs explicit handling: store the current session key on the user
record, and on sign-in delete the previous session before creating the new one. The previous
device is signed out immediately.

### 5.6 Audit

Every status change writes an `AuditLog` row **inside the same transaction** as the change it
records (`BR-31`). If the change rolls back, so does its audit row.

Revision 1 enforced append-only with SQLite triggers. Django's schema editor rebuilds tables
during migrations and can drop triggers attached to them, so enforcement moves into the model:
override `save()` to reject updates to an existing row, and override `delete()` to raise.
A database-level rule returns after the PostgreSQL move.

At roughly 300 positions a day, the table grows by about 110,000 rows a year. Keep it
indefinitely.

### 5.7 Language

Georgian and English, Georgian by default. UI strings live in
`Frontend/shared/i18n/{ka,en}.json`. Domain error messages arrive from the server in both
languages.

**A Georgian speaker must review the warehouse vocabulary before launch.** A literal
translation of "position" or "claim" will get the app mocked on the floor.

### 5.8 Files

Photos: `media/photos/YYYY/MM/<uuid>.jpg`, resized to 1600 px on the long edge, JPEG quality
80, about 200 KB. A nightly command deletes files older than 14 days, clears the path, and
keeps the record (`BR-79`).

---

## 6. The 1C boundary

One class, two implementations. Nothing else in the codebase knows 1C exists.

```python
class OneCClient(abc.ABC):
    @abc.abstractmethod
    def get_stock(self, keys: list[str]) -> dict[str, int]: ...                   # BR-82, BR-90
    #   keys are product keys, brand~article — the article alone names no product

    @abc.abstractmethod
    def get_catalog(self) -> list[OneCProduct]: ...

    @abc.abstractmethod
    def get_order(self, doc_year: int, doc_number: str) -> OneCOrder | None: ... # BR-65

    @abc.abstractmethod
    def list_open_orders(self) -> list[OneCOrderRef]: ...                        # BR-65
```

Outbound events are written to the `OutboxEvent` table in the transaction that caused them —
order collected, good return, write-off, forwarded discrepancy (`BR-16`) — and a background
process, `manage.py sync_1c --loop`, sends them to 1C through `send_events` (`BR-62`, revised
2 October 2026; 1C polls nothing). The same process reads barcodes from 1C through
`get_barcodes` (`BR-37`). Stock lookups, reconciliation and a first-time barcode lookup are the
calls made while somebody is waiting.

**`FakeOneCClient` is a deliverable, not test scaffolding.** It generates realistic Georgian
orders with mixed departments, discounts, and both channels, and a management command drives
it to simulate updates and deletions. **The whole system must demonstrate end to end with no
1C access at all.** This is the mitigation for risks R-1 and R-2, and it is what keeps the
timeline viable while the client's 1C developers work in parallel.

Wire format and payloads: [`04-api-specification.md`](04-api-specification.md).

---

## 7. Background jobs

No in-process scheduler. cron runs management commands, which keeps the process model simple
and every job independently runnable by hand.

| Command | Schedule | Does |
|---|---|---|
| `flag_stalled_outbox` | every minute | Flags events undelivered beyond 10 minutes, and raises a manager alert past 30 (risk R-9). |
| `purge_photos` | daily 03:00 | Deletes photos older than 14 days (`BR-79`). |
| `backup_database` | daily 02:00 | `VACUUM INTO` a timestamped copy, gzip, 30-day rotation, off-box upload, plus a spreadsheet export of products and barcodes, brand column included. |
| `clearsessions` | hourly | Django's built-in command. |
| `reconcile_orders` | every 30 min | Compares WMS open orders against `list_open_orders()` and alerts on divergence (`BR-65`). |

Every command is idempotent and safe to run twice.

**One command is not on a schedule and is run by a person:**

| Command | Run when | Does |
|---|---|---|
| `reset_password <username>` | Nobody can sign in | Prints a temporary password for one account and forces its replacement (`BR-95`). |

`BR-95`'s screen covers every ordinary case — a picker forgets and a manager
resets it; a manager forgets and the other manager does. The client has two managers, so
that holds until **both are locked out at once**, and then there is no screen left
to fix it from. This is the way back, and it deliberately requires a shell on the
server: somebody who has that can already read the database and edit the code, so
the command grants them nothing new, while a recovery code mailed nowhere would
be a permanent weakness for a case that may never happen. Add `--reactivate` if
`BR-86` has closed the account.

---

## 8. Concurrency

Three rules must hold when several pickers act at once. Two are enforced by the database, and
the third by an atomic query.

### BR-02: one pending position per picker

A partial unique index, expressed in the model so both databases generate it:

```python
class Meta:
    constraints = [
        models.UniqueConstraint(
            fields=["holder"],
            condition=Q(status="pending"),
            name="uniq_one_pending_position_per_picker",
        ),
    ]
```

A second claim raises `IntegrityError`, which the service maps to
`409 PICKER_ALREADY_HOLDING`. **No service code can violate this rule.**

### BR-01: a position is claimed exactly once

**Do not use `select_for_update()`.** It does nothing on SQLite, so the code would read as
though it locks while racing freely, and the defect would surface only after the PostgreSQL
move.

Use a conditional update and count the affected rows:

```python
with transaction.atomic():
    updated = (Position.objects
        .filter(id=position_id, status="vacant")
        .update(status="pending", holder=user, claimed_at=now))

    if updated == 0:
        raise WmsError("POSITION_ALREADY_HELD", holder_name=...)
```

A single `UPDATE ... WHERE status = 'vacant'` is atomic on both databases. Zero rows affected
means another picker won the race, and the response carries the current holder's name so the
UI can show *"Collecting by …"*.

### BR-40: over-quantity is impossible

One `transaction.atomic()` block covers the whole scan: resolve the barcode, confirm this
picker holds the position, check that `qty_picked + multiplier <= qty_required`, insert the
scan, update the position, and complete the order if that was the last one.

With `transaction_mode: "IMMEDIATE"`, the write lock is taken as the transaction opens, so two
scans cannot interleave. A `CheckConstraint` backs it up, so an over-picked row cannot persist
even from a defective service.

### Load

Peak load is roughly 8 scans per second in the worst case. SQLite handles orders of magnitude
more. There is no performance question here, only a correctness one, and the three mechanisms
above settle it.

---

## 9. Client behavior

### 9.1 Connectivity

Claiming and scanning **require the network** (`D-3`). Server-authoritative locking is the
entire guarantee against double-picking, so it cannot work offline.

- **In-flight retry.** A failed claim or scan retries with backoff for up to 30 seconds behind
  a persistent *"ქსელი არ არის — ვცდილობთ"* banner.
- **Idempotent scans.** Every scan carries a client-generated UUID, unique in the database.
  A retry after a lost response cannot count twice.
- **Readable cache.** Lists stay visible when offline, marked stale, with actions disabled.

### 9.2 The scanner interface

```ts
export interface ScannerProvider {
  start(onScan: (barcode: string) => void): Promise<void>;
  stop(): void;
  isSupported(): boolean;
}
```

`BarcodeDetectorScanner`, then `ZxingScanner`, then `CapacitorMLKitScanner` if needed. The
`BR-72` cooldown lives here: ignore the same barcode value for 1200 ms, or until a different
code appears. Ten bottles need ten presentations; one bottle held in frame counts once.

---

## 10. Testing

| Level | Tool | Covers |
|---|---|---|
| Unit | pytest | Barcode resolution and multipliers, order diffing, grouping, money, Tbilisi business date |
| Integration | pytest-django | **Every one of the 83 rules gets at least one test named for it**, such as `test_br40_rejects_pack_exceeding_required_quantity` |
| Concurrency | pytest with threads, against a real SQLite file | Two pickers claiming one position: exactly one wins. Two scans on one position: no over-count. **These must run against a file, never `:memory:`**, because in-memory SQLite does not reproduce the locking behavior |
| API | DRF `APITestCase` | Auth, permission classes, `IsClockedIn`, every error code |
| End to end | Playwright | Full pick; discrepancy through forward, 1C update, and auto-resolve; return; write-off; report |
| Manual | Real phone, real aisle | **EAN-13 on curved bottles under warehouse lighting, week 2, non-negotiable** |

The rule-named tests are the acceptance evidence. **A rule with no test is not implemented.**

---

## 11. Deployment

One small cloud virtual machine, about €15 to €25 a month (`D-13`). 2 vCPU, 4 GB RAM, 40 GB
**local SSD**.

- gunicorn with **sync workers** under systemd. Start with 3.
- Caddy in front: automatic HTTPS, reverse proxy, static hosting for both frontends.
- Restrict `/api/1c/**` to the client's public IP where possible, alongside the shared secret
  (`BR-66`).
- Nightly off-box backups.
- Structured JSON logging, 14-day rotation.
- `GET /health` reports a database write probe, outbox depth, and last contact with 1C.

**Three SQLite constraints deployment must respect:**

1. **Local disk only.** SQLite over NFS or SMB corrupts. If the host offers only network
   storage, revisit the database choice.
2. **One machine.** Several gunicorn worker processes on one machine share the file safely under WAL
   and `IMMEDIATE`. Pickers on separate machines corrupt it.
3. **Photos on disk**, never in the database.

Configuration through environment variables: `DJANGO_SETTINGS_MODULE`, `SECRET_KEY`,
`DATABASE_PATH`, `ONEC_ADAPTER`, `ONEC_SHARED_SECRET`, `ONEC_BASE_URL`, `FCM_CREDENTIALS`,
`MEDIA_ROOT`.

**Four of those are refused at import when production starts, rather than
degrading quietly.** Each has a development default that is correct in
development and dangerous on a deployed machine, and none of them shows any
symptom once it is running.

| Variable | Refused when | Because |
|---|---|---|
| `SECRET_KEY` | unset, or the development placeholder | Sessions, CSRF tokens and reset links all derive from it, so every one becomes forgeable. |
| `ONEC_SHARED_SECRET` | unset, or the development placeholder | It is the whole of the authentication on `/1c/*` (`BR-66`), and the placeholder is committed to the repository. Caddy's IP restriction is a second layer, on another machine. |
| `ONEC_ADAPTER` | not explicitly `real` or `fake` | The default is `fake`, and `FakeOneCClient` reports **invented stock levels that look entirely plausible and never change** — the opposite of `BR-82`. Choosing `fake` on purpose stays supported; leaving the choice unmade does not. |
| `ONEC_BASE_URL` | empty while `ONEC_ADAPTER=real` | Every stock lookup answers `ONEC_UNAVAILABLE`, for a reason no log line names. |

**Test a restore before launch.** An untested backup is not a backup.

---

## 12. Milestones

| # | Milestone | Contents | Complete when |
|---|---|---|---|
| **M1** | Foundation, 2 wks | Django project, uv, models, migrations, auth, sessions, shifts, users, audit, `FakeOneCClient` | A manager creates a picker; the picker clocks in and sees a fake order. |
| **M2** | Catalog, 2 wks | Products (brand + article), department mapping and review list, spreadsheet barcode import with validation, no-barcode and shared-article lists | The real barcode spreadsheet imports cleanly and reports its rejects. |
| **M3** | Picking, 3 wks | Claim, scan, multipliers, over-quantity, discrepancies, force-release, **all concurrency tests green** | Two pickers cannot claim one position. A 20-box against an order for 12 is refused. |
| **M4** | Scanning on device, 1 wk | PWA install, camera, cooldown, red and green, **real-bottle field test** | Ten bottles scanned in an aisle, on the real phone, at acceptable speed. |
| **M5** | Orders and 1C, 2 wks | Webhook inbox, idempotency, full-order diff, return-to-shelf, grouping, outbox, reconciliation | Fake 1C can add, reduce, and delete lines, and the app responds correctly every time. |
| **M6** | Returns and flawed goods, 1.5 wks | Return scan, good and flawed paths, photo capture, register, write-off, purge | A flawed item goes from aisle to written off with a photo, and the photo disappears at 14 days. |
| **M7** | Manager and reports, 2 wks | Dashboard, polling, picker KPI, queues, report with spreadsheet and PDF export | The report reconciles line by line against a 1C printout. |
| **M8** | Hardening, 2 wks | Push, Georgian review, end-to-end suite, deployment, backup and restore drill, docs | The restore drill passes and the Georgian terminology is signed off. |
| **M9** | Pilot, 1 wk | **Paper alongside the app, one team** (`D-17`) | One week, one team, with no fallback to paper needed. |

**About 16.5 weeks, so roughly 4 months.** Only M5's switch to the real 1C depends on the client's
developers (risk R-1). Every other milestone runs against `FakeOneCClient` and is unblocked.

---

## 13. Definition of done

A milestone is complete when every rule it touches has a passing test named for it, no rule
logic sits outside `services.py`, both languages render, errors carry stable codes, the audit
log records every status change, and it runs on the deployed environment rather than only on a
laptop.

---

**Sources for the SQLite configuration in [3.1](#31-django-51-is-a-hard-minimum):**
[Optimal SQLite settings for Django](https://simonwillison.net/2024/Jun/13/optimal-sqlite-settings-for-django/) ·
[Django SQLite production config](https://blog.pecar.me/sqlite-django-config/)
