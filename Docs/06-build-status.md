# WMS — build status and handover

**Revised:** 2 October 2026 — events go to 1C and barcodes come from it (§3)
**Purpose:** everything a new session needs to continue this build.
**Companions:** [`01-business-process.md`](01-business-process.md) ·
[`02-technical-specification.md`](02-technical-specification.md) ·
[`03-database-schema.md`](03-database-schema.md) ·
[`04-api-specification.md`](04-api-specification.md) ·
[`05-frontend-specification.md`](05-frontend-specification.md) ·
[`07-1c-integration-brief.md`](07-1c-integration-brief.md)

Documents 01 to 05 describe **what to build**. This one records **what has been
built, how it was verified, what was decided along the way, and what is left**.
Where the two disagree, 01–05 win — except where this document records a
deliberate deviation, each of which is marked and reasoned.

---

**Start here on a new session:** §1 says where things stand, **§7a is the
ordered plan and the only part that needs acting on**, §7b is what running it
costs, and §11 holds the working agreements that keep this codebase coherent.

---

## 1. Where the project stands

**The backend, the manager application and the picker application are all
complete.** All eleven backend modules, all seven manager screens, and every
screen in doc 05 §2's map — the **stock library** landed on 23 August 2026 and
was the last one.

The picker app has been driven end to end against the running backend and, in
part, against a real camera and a real bottle: sign in, clock in, claim, scan to
completion, report a shortage, take a return, put units back on a shelf, look up
what is on a shelf, and clock out.

**Everything doc 05 describes is now built**, including the two things that were
outstanding on 24 August: the offline banner and the installable app. The
manager's per-person view and the report's unscanned figure closed the last two
gaps in the specification.

> **One thing changed underneath all of it on 25 August.** The warehouse told us
> that **an article does not identify a product** — two brands stamp the same
> part number on different parts — and that 1C sometimes registers one product
> twice at goods-in. `BR-90` to `BR-92`, through every document and through the
> backend: a product is keyed on brand and article, and a JAPKO box scanned
> against a FEBI line now goes red. §3's *A product is a brand and an article*
> records the decision and the two things building it changed. **The screens
> have since caught up.** Eleven now render the brand beside the article — every
> product row in both applications, the catalogue's shared-article tab, the two
> issue queues, the flawed register and the barcode import's preview. That was
> the rest of §7a step 0 and it is done.
>
> The last of it was subtler than adding a column: four endpoints were sending
> the composite key `FEBI~1234` in a field named `article`, so three manager
> screens and one **picker** screen printed a database join where a part number
> belongs. `92c2aaf` and `c78d0c3` split them, and a test now asserts the
> separator appears nowhere in the barcode import's whole response — the leak
> fails nothing, so only a test looking for it will catch the next one.

**Complete is not the same as ready.** **§7a is the ordered plan**, and it is the
one part of this document a new session needs to act on; §7b is what running it
costs. What is left divides into
three kinds, and confusing them is how a project like this stalls:

- **Code that is agreed and unstarted** — the native app, push delivery,
  automated browser tests, a QA pass, two loose enums. Roughly two weeks.
- **Work only the client can do** — the 1C side (now including barcodes), a server.
  Longer than anybody expects, and it decides the date.
- **Field validation** — a phone in an aisle, then a pilot week. Neither can
  happen before deployment, because a browser refuses the camera without a
  secure connection.

Everything is now **in git**, which it was not before. The first commit covers the
whole tree as it stood; everything since is one commit per change with the
reasoning in the message. Since 25 August 2026 it is also on GitHub, privately,
at <https://github.com/Xarataa/wms>.

**The live branch is `dev`, in all three repositories** — Mate's, and final by
the user's decision on 2 October 2026. `main` has everything up to 8 September;
`dev` carries his 17 September fixes and the 2 October 1C changes on top.
§8's older branch notes predate the merge of `refactor/shared-ui-tokens` into
`main` and are kept as history.

| | |
|---|---|
| Backend tests | **942** |
| Backend coverage | **94%** over `apps/`, measured 2 October 2026 |
| Frontend tests | **199** in `shared/` and **46** in `picker/`, passing |
| API endpoints | 57, fully typed; no untyped responses, no `operationId` collisions |
| Import cycles | **0**, verified by `tests/test_import_graph.py` |
| Business rules with a test named for them | **90 of 93**; `BR-97` is checked in `picker/` |

**The random-order claim has been dropped from that table, deliberately.** It
read "passing in random order, reverse order, and across repeated runs" and
nothing in the project can produce that any more: `pytest-randomly` is not among
the dependencies and no plugin provides it. The suite may well still pass that
way — it did when the line was written — but nothing has checked in some time,
and doc §11 is explicit that a claim nothing verifies is worse than no claim.
Adding the plugin back is a small, worthwhile change with its own failures to
read; it is not on §7a because nobody has asked for it.

**A second claim of the same kind has been made true rather than withdrawn.**
"0 import cycles, verified by an AST-based detector" was accurate and the
detector was not in the repository, which §11 says is worse than not claiming
it. `tests/test_import_graph.py` is that detector. It measures **modules and
top-level imports**, which is the level a circular import actually fails at — at
*app* granularity this codebase has loops on paper (`orders`/`picking`,
`returns`/`integration`) and every one of them is either a string foreign key, a
`X.services → Y.models` data edge with nothing coming back, or a deliberate
function-local import. Asserting the coarser picture would fail today for
reasons nobody wants changed.

**BR-72** (one scan per presentation) now has tests, in `picker/`, which is why
that package has a suite at all — and writing them changed the rule's numbers
twice, against a real bottle. It is a **600 ms gap** measured from the last
sighting, plus a **1500 ms floor** between two counts of the same code, not doc
02 §9.2's single 1200 ms cooldown. See §5.

**BR-84** (visual feedback only, no sound) remains the one rule with no test
named for it: it is the *absence* of an API
call, and what actually guarantees it is that nothing in the picker app
constructs an `Audio` or touches `AudioContext`.

Doc 01 now defines **93** rules. `BR-88` and `BR-89` were added on 23 August 2026, and `BR-39`, `BR-46` and `BR-69` were corrected the same day — all in §3. `BR-13` and `BR-74` were both widened on 24 August 2026, after the user found an assigned order that was still everybody's — see §5. `BR-90` to `BR-92` came with brand-and-article, **`BR-93` and `BR-94` on 3 September 2026** — a cleared flawed report has to get back on a shelf, and goods with no barcode are named from the catalogue rather than scanned — and **`BR-95` and `BR-96` on 4 September 2026** — a way back in for a forgotten password, a phone that stays signed in, and **`BR-97`** — the damage photo is taken in the app and cannot be an existing picture. The two rules with no backend test named for them are still `BR-72` and `BR-84`, both scanner rules, and both for the reasons above.

**This count and the two above it had all drifted**, which §11 is explicit about: a number nothing has re-measured is worse than no number. They are measured as of 3 September 2026, and the coverage figure is `pytest --cov=apps` with no omissions — the older **98%** was a smaller `apps/` tree, not a regression in what is tested.

**The 8 September count is 953, and how it got there is worth a sentence**, because the arithmetic does not work without it. The table said **932**, which was correct for the backend at `6e67bf2`. `c1690e3` then landed in the submodule carrying thirteen tests, and this document — which lives in the parent repository — did not move with it. So the suite collected **945** before BR-39's widening added the eight that make **953**. Both figures were measured with `pytest --collect-only` minutes apart on the same machine.

**The 2 October count is 942, fewer than 953, and on purpose.** Mate's `dev`
branch took it to 963. Fifty-seven tests then went with the barcode import, the
hand-added barcodes and the warehouse labels — features that no longer exist now
that 1C holds the barcodes — and new ones came in for event delivery and reading
barcodes from 1C. Measured with `pytest --collect-only`.

**The general point is §8's, not §11's.** This was not a number nobody re-measured; it was a number in one repository describing a suite in another, and the two are committed separately by design. A submodule commit that changes a count leaves the count behind unless the parent is committed with it — which is the same two-commit shape §8 already warns about for the code, applied to the documentation.

### Running it

Two processes. **The backend must be running first**, or every screen loads and
then reports that it cannot reach the server.

```bash
cd Backend && uv run manage.py runserver
```

```bash
cd Frontend && pnpm dev:manager
```

| | |
|---|---|
| API | <http://localhost:8000> |
| Manager | <http://localhost:3001/manager/> |
| Picker | <http://localhost:3000> — sign-in, clock-in and the shell |

**The manager is not at `localhost:3001`.** It is built with
`basePath: "/manager"` because in production Caddy serves the picker at the root
of the same origin and the two would otherwise collide over `/_next/`. The
`pnpm dev:` scripts print the right address on start.

Seeded manager: **`lasha` / `change-me-2026`**. Pickers `gio` `levan` `saba` `marco`
`dato` `ana` `zura` `nika` share the same password. Note that `change-me-2026` is seven
characters and the app requires eight for a password *change* — deliberate,
since a seeded password is meant to be replaced.

```bash
cd Backend && uv run manage.py seed --with-catalog --orders 3
```

`manage.py fake_1c {new,update,delete,list,reset}` drives orders through the
**real webhook path**, so signatures, replay protection and full-order diffing
are all exercised as they will be against the real system.

---

## 2. What is built

### Backend — complete

| # | Module | What it does |
|---|---|---|
| 0 | project skeleton | uv, split settings, SQLite in WAL + `IMMEDIATE`, Argon2, DRF, error envelope |
| 1 | `common` | audit log, error envelope, permission classes, money, Tbilisi time, ETag |
| 2 | `accounts` | users, one-device sessions, shifts, BR-70 gating |
| 3 | `catalog` | articles, departments, barcodes with pack sizes, spreadsheet import/export |
| 4 | `orders` | intake from 1C, full-order diffing, BR-50 Tbilisi-day grouping, stock library |
| 5 | `picking` | claim, scan, over-quantity, discrepancies, return-to-shelf, picker KPI |
| 6 | `returns` | good returns, flawed items with photos, write-off, 14-day photo purge |
| 7 | `notifications` | fan-out to clocked-in pickers and managers, feed, push registration |
| 8 | `integration` | `OneCClient`, `FakeOneCClient`, webhook inbox, outbox, reconciliation |
| 9 | `reports` | dashboard, picker KPI, assignment, priority, force-release, issue queues, report + exports |
| 10 | jobs & web access | JSON logging, read-only admin, LAN access, full deployment materials |

#### Dependency graph — acyclic, verified by script

```
common         → (nothing)
accounts       → common
catalog        → common
notifications  → accounts catalog common
orders         → catalog common integration notifications picking
picking        → accounts catalog common integration notifications orders
returns        → catalog common integration notifications
integration    → accounts catalog common notifications orders returns
reports        → accounts catalog common integration orders picking returns
```

`orders ↔ picking` is an app-level edge but **not** a Python import cycle:
`picking.models` references orders by string FK and imports no Python from it.

#### Module 10 in detail

1. **Structured JSON logging** — `config/logging.py`. One object per line, UTC,
   with the process id (three workers share one stream) and `extra=` fields
   promoted to real keys. Georgian is not escaped. An unserialisable extra
   degrades to its repr rather than raising *inside* the logging call and taking
   the error being reported with it. Development prints plain text.
2. **Read-only Django admin** — every model registered, nothing writable, and
   the tests enumerate the registry rather than naming models, so a model added
   later is covered the day it appears. `auth.Group` unregistered entirely.
3. **Deployment materials** — `Backend/deploy/`: systemd unit (3 sync workers,
   bound to localhost, secrets in a root-owned 0600 file), Caddyfile, crontab,
   journald retention, environment template, off-box backup script, and a
   runbook. Every placeholder is marked `TODO`; `grep -rn TODO Backend/deploy/`
   lists them.
4. **Restore drill run** — snapshot, gunzip, `-wal`/`-shm` removed, integrity
   check ok, foreign-key check clean, row counts intact.

**The deployment files are tested** (`tests/test_deploy_config.py`), which is
unusual and deliberate: this codebase's most expensive bugs were all
configuration that looked right and did nothing. The tests check every scheduled
cron command against Django's command registry, that Caddy forwards the header
`prod.py` is configured to trust, that the proxy port matches the bind port, and
that the example environment file ships no secret.

### Frontend — both applications complete

Next.js 16 · React 19 · TypeScript · Tailwind 4 · pnpm workspace. See
[`../Frontend/README.md`](../Frontend/README.md) for the day-to-day commands.

| Part | State |
|---|---|
| `shared/` types, money, time, i18n, errors, API client, UI primitives | ✅ |
| `manager/` sign-in, password gate, shell | ✅ |
| `manager/` dashboard · orders · two issue queues · flawed · people | ✅ |
| `manager/` catalogue — products and barcodes | ✅ |
| `manager/` reports | ✅ |
| `picker/` sign-in · password gate · clock-in gate | ✅ |
| `picker/` shell, bottom navigation, lock banner | ✅ |
| `picker/` orders — list, and one order's positions with claim and release | ✅ |
| `picker/` collection — scanning, cannot-find, not-enough | ✅ |
| `picker/` returns — good, flawed, flawed-found-on-shelf | ✅ |
| `picker/` return-to-shelf | ✅ |
| `picker/` profile — stats, monthly history, language, clock-out | ✅ |
| `picker/` stock — search, live 1C totals, the 1C-down state | ✅ |

---

## 3. Decisions taken during the build

Each of these is deliberate. A new session should not "fix" them without reading
the reason.

### Architecture

| Decision | Reason |
|---|---|
| **Next.js 16, not Vite.** Doc 05 §7 assumed Vite. | The user asked for it. The workspace and the two-app split are unchanged; only the builder differs. |
| **Both apps are static exports** (`output: "export"`). Caddy serves plain files; **nothing Node runs on the VM**. | Doc 02 §2 keeps the machine to as few moving parts as possible, and there is nothing for a server to render when every screen is behind a login and polls from the browser. It is also exactly the shape Capacitor wants for the eventual native build. |
| **A single order is `/orders?id=10002`**, not `/orders/10002`. | A static export can only emit pages it can name at build time; order ids are not knowable then. Nobody bookmarks a warehouse order. |
| **No rewrites in development**, so the apps call Django cross-origin. | Next's rewrites need a Node server. `config/settings/dev.py` lists ports 3000 and 3001 for this. Production is one origin behind Caddy. |
| **Manager built with `basePath: "/manager"`.** | Caddy serves the picker at the root of the same origin; without the prefix the two fight over `/_next/`. |
| **Noto Sans Georgian, self-hosted.** | The Next scaffold ships a Latin-only font: every Georgian character would fall back to whatever the operating system had, differing between a manager's desktop and a picker's phone. Self-hosted so nothing depends on Google being reachable from a warehouse. |

### Money on the wire — settled 22 August 2026

**Quoted decimal strings** (`"150.0000"`), never JSON numbers and never E4
integers. Docs 04 and 05 have been updated to match; the `unitPriceE4` /
`netE4` names from Revision 1 are gone.

Decimal strings won because the backend already emitted them per doc 02 §5.1's
`COERCE_DECIMAL_TO_STRING`, the report serializers were finished and tested, and
it is the shape 1C already sends — so money keeps one form end to end.

**The rule that carries into every screen: parse money with a decimal library at
the render boundary, never with `parseFloat`.** `shared/src/lib/money.ts` does
this with `bigint` minor units and **exports no arithmetic at all**: every total
and VAT figure is computed by the backend under BR-43 and sent whole. A total
added up on screen will eventually disagree with the exported spreadsheet over
the same data.

### A product is a brand and an article — settled 25 August 2026

**Raised by the user, from the warehouse floor, and it invalidates an assumption
every document made from Revision 1 onward.**

Two facts arrived together and only one of them was a problem.

**Fact one: two brands share an article.** JAPKO `1234` and FEBI `1234` are two
different brake pads. `Article.article` was the primary key, so the second one
to arrive from 1C would not create a row — it would **update the first**. One
record, a name that flips to whichever arrived last, and *both* brands' barcodes
hanging off it. A picker holding the JAPKO box against the FEBI line would have
scanned it and been shown a **green tick**. That is `BR-03` — the single
guarantee this system exists to provide — gone silently.

It has a second, louder face: `BR-45` rejected a payload carrying one article
twice, so an order containing both brands would have been **refused outright**.
That is the failure the client would have hit first.

**Fact two: 1C registers one product twice**, by accident, when goods arrive and
somebody enters them at receiving. One product, two 1C codes, both live, both
carrying stock.

**The first design filed fact two under `BR-89` and was wrong.** `BR-89` models
a *renumbering*: old number dies, stock drains over months, and it is built as a
chain the code walks. This is not that — both codes live forever. A chain
already needs three helpers to answer "is this the same product", and every new
place that asks is a place to forget. Rare, tolerable. Routine, it leaks into
stock, reports, review queues, labels.

**What settled it was choosing the key.** The candidates were 1C's own code, and
brand plus article.

| | 1C code as key | Brand + article as key |
|---|---|---|
| Solves two brands, one article | yes | yes |
| The double registration | needs a manager to merge, every time | **collapses on its own** — same brand, same article, same key |
| Needs something new from 1C | yes, and it runs on their calendar | **no** |
| Domain fit | an internal identifier | **how the whole auto-parts trade identifies a part** (TecDoc is keyed on exactly this) |

Brand plus article won on every row. The duplicate registration stops being a
feature at all: both entries resolve to one product, one set of barcodes, one
position, and the warehouse never learns it happened. `BR-89` narrows back to
the renumbering it was written for, and `BR-92` records what stays with 1C —
their stock is split across two records and their operator has two to choose
between, neither of which is reachable from here.

**Where the brand comes from, given 1C sends no brand field.** A real 1C
document settled this: the brand is the **first segment of the product name**,
before the first ` - `, in six of six samples — `JAPKO - ფილტრი ზეთის`,
`BAYRO - 05W20 - BXL SP - 12X1ლ`, `MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ`.

**Read the first segment only.** The same document carries the trap:
`JAPKO - ფილტრი ჰაერის - HYUNDAI SONATA 2014+ KIA OPTIMA 2015+ 2.4` names three
manufacturers and belongs to the first. Searching the whole string finds all
three and settles nothing.

**The safety is in the scope, not in the parsing** (`BR-91`). The brand is read
**only where an article carries more than one product**. One product on that
article and the name is never opened at all — the overwhelming majority of
lines, and the reason a badly formatted name cannot break an ordinary order.
Where it is shared and the segment names exactly one candidate, the line
resolves. Where it names none or several, the position **blocks and asks a
manager**, and the answer is remembered so the same line never asks twice.

**Never guessed at.** A wrong guess here is a picker scanning the wrong goods
and being believed, which is the one outcome the whole system exists to prevent.
A blocked position is merely slow.

**A discrete brand field from 1C is still worth having** and is asked for as
`Q-7` in doc 01 and §7 of the brief. It is preferred over the parsed value when
it arrives and changes nothing else. **Nothing waits for it** — see `D-18`.

**Two things building it changed, and the documents were corrected to match.**

*The manager needed no new route.* `BR-91` originally had an unresolvable line
block on its own and a manager answer through
`POST /manager/positions/:id/resolve-product`. Writing it made the shape
obvious: a line naming a shared article with no brand is recorded under no
brand, so it **carries no barcodes**, so `BR-61` already blocks it at claim time
and already tells the manager when the order arrives — and `BR-89`'s link is
already how a manager says two records are one product. Two tested rules, doing
exactly this, together. The endpoint would have been a **second stateful gate**
in a pipeline that has one, which §11 warns about and which produced three
scanner defects the last time somebody added one. It is gone from doc 04.

*A brand nobody holds yet is not an error.* The first draft blocked a line whose
brand matched none of an article's existing products. But two manufacturers
sharing a part number is precisely the evidence that a third can, so
`BOSCH~1234` is a **new product**: it lands unreviewed with no barcodes and
`BR-61` holds it until the walk-through reaches it. That branch could never
fire, and a reason that can never fire is worse than no reason — it survives in
the translations and the documentation and sends whoever reads them looking for
a case that does not exist.

**And three places were leaking the product key to 1C**, found by a test that
asserted on the wrong shape and turned out to be right: every outbox event, the
report export, and the stock lookup were sending `MOBIL~151776`. The key is
ours — a separator so one column can be a primary key — and 1C has never heard
of it; an operator would have read a part number matching nothing. Brand and
article cross that boundary apart now, which is also the only shape that lets 1C
sum a product they registered twice (`BR-92`).

**And the seeder had been mapping departments by the wrong key**, found by
running it: the fake catalogue lists departments against article numbers and
the loop looked them up by product key, so every match missed and the whole
warehouse seeded as `parts`. Oils and tyres would have queued to the wrong
team on any machine anybody ran this on.

### A team a manager could not change — 26 August 2026

Found by the user on the people screen: `განყოფილება` was a plain label, with
no way to move somebody between oils and parts.

**Not a regression, and not missing from the backend either.**
`PATCH /api/manager/pickers/:id` has accepted `team` since the first commit,
`update_account` validates it, and doc 05 §3.7 spells out *"Create, edit,
change team, deactivate"*. The screen rendered `teamLabel(person.team)` as
text and stopped there. Deactivation, the harder half of the same row, was
wired up; the easier half was never noticed as absent, because a label and a
control look alike in a specification.

The gap survived because **BR-14 had three tests and all three were about
creating an account** — that a picker needs a team, that a manager gets none,
that the database refuses a teamless picker. Nothing asked whether a team could
be *changed*, so nothing failed when the control was not there.

**Moving somebody mid-pick is allowed, deliberately.** A held position stays
theirs and can still be scanned to completion — `record_scan` checks the holder
and not the department — while `claim_position` reads the new team. So a picker
moved this morning finishes what is in their hands and takes the other team's
work next. Refusing until they were empty-handed would have made a manager wait
on a picker to solve a rota problem.

### Events go to 1C, and barcodes come from it — settled 2 October 2026

Two changes from the 1C side's own brief (the Georgian `endpoints.pdf` of
8 September, sent to the client's developers), built on Mate's `dev` branch.

**1. The WMS sends its events; 1C polls nothing.** The brief's §6. The outbox
stays exactly as it was — every event is written in the transaction that caused
it — but instead of 1C calling `GET /api/1c/outbox` and `POST …/ack`, which are
**gone**, a background process (`manage.py sync_1c --loop`,
`deploy/wms-1c.service`, the `onec-sync` container) posts to
`{ONEC_BASE_URL}/events`:

- at most **100 per request, oldest first**;
- ids in `accepted` are delivered, and a `200` with no list is the whole batch;
- anything else — left out, a non-200, no answer, a timeout — goes again **from
  the same place, in the same order**, so nothing is skipped;
- the wait doubles from 5 seconds to a ceiling of **5 minutes**, read off the
  head of the queue (`retry_delay_seconds`), because everything waits behind it.

**One event 1C refuses for ever holds up everything behind it.** That is the
price of keeping order, and it is deliberate: `flag_stalled_outbox` alerts the
managers at 30 minutes, which is the same alarm a silent 1C always raised.

**Every call to 1C is now signed**, `X-Signature` over the exact bytes sent. The
old `X-Shared-Secret` header carried the secret itself and was never in any brief.

**2. 1C holds the barcodes; the WMS reads them.** The warehouse walk-through,
the import spreadsheet, the manager's add and remove, the "unfiled" list and the
label screen are all gone. Two new 1C calls, `POST {base}/barcodes` (per brand
and article) and `POST {base}/barcode-lookup` (one code), proposed in doc 07
§5.5–5.6 — **1C has not confirmed their shape yet**, and it is one function each
in `apps/integration/onec.py` to change when they do.

The copy is the same `Barcode` table, `source = onec`, so **scanning, BR-72,
BR-40 and BR-61's blocking did not change at all**. What changed is who fills it:

- `fetch_missing_barcodes`, in the same worker, asks for every product on an
  open order whose `barcodes_fetched_at` is empty. **Never inside 1C's own
  webhook** — its HTTP service may be single-threaded and busy sending it.
- **BR-61's alert moved** from intake to after 1C answers. At intake nobody has
  asked yet, so every new order would have been announced as a catalogue gap.
- **A claim on a product nobody has asked about asks itself**, so a stopped
  worker cannot stop picking.
- **A code nobody has seen is looked up once**, before the scan's transaction
  opens — under SQLite that transaction holds the write lock, and a three-second
  call inside it would stall every picker. 1C down then says `ONEC_UNAVAILABLE`,
  not `UNKNOWN_BARCODE`, because they are different answers.
- **1C is the master** (BR-80): a code it names for another product moves. And
  nothing is deleted for being absent from an answer — a reprinted bottle keeps
  both codes (BR-39).

`BarcodeImport` and the older `source` values stay, for the rows written while
the WMS kept its own catalogue. The export stays too: the department mapping is
still the warehouse's own record.

### The picker's phone carries a token — settled 23 August 2026

The user chose this over deferring it, and doc 06 §8 had already flagged it as
the one decision that must be taken **before** the picker's sign-in screen
rather than after. The screen is the thing that would have had to be written
twice.

**The manager app is untouched and still signs in with the session cookie.** The
picker app asks for a device token instead, because it ships as a downloadable
app: wrapped in Capacitor it runs from `capacitor://localhost`, so every API
call is cross-origin and `SameSite` makes the cookie unreliable.

What matters about the shape it took:

| Decision | Reason |
|---|---|
| **One `DeviceToken` row per person, a `OneToOneField`.** | That *is* BR-54, in the database rather than in a service check — the same rule `current_session_key` carries for sessions. |
| **Both credentials are revoked on every sign-in, whichever is being issued.** | One signed-in device has to mean one device, not one of each kind. Signing in at a desk ends the phone's token; signing in on the phone ends the desk's session. A picker whose phone kept answering after they signed in elsewhere would be exactly the hole BR-54 exists to close. |
| **Issuing a token does not call `django_login`.** | One person, one live credential. A session created alongside the token would be a second way in that nothing signs out. Verified in the browser: after signing in, the picker app holds a token and **no session cookie**. |
| **Only the SHA-256 is stored.** The plain token is returned once. | A copy of the database yields nothing replayable. Not a slow hash deliberately — this runs on every request, and 43 characters from `secrets` have nothing a dictionary shortens. |
| **No `last_used_at`.** | It would be a database write on every authenticated request — `/me` alone is one per picker every three seconds — each taking SQLite's single exclusive write lock away from the scans and claims that need it. |
| **A bad token is treated as no token**, not as its own error code. | Expired, revoked, never valid: the answer the app needs is the same one it already handles, `NOT_AUTHENTICATED` → sign-in screen. Doc 05 §1 asks for one designed state per code, not one per cause. |
| **Token authentication is opt-in per app** (`enableDeviceTokenAuth`). | **The trap, and it is not tidiness.** Both apps are served from one origin in production, so they share one `localStorage`. A client that simply read the stored token would have the manager app sending a picker's token on every request — and the server checks the token before the session cookie, so the manager would silently be answered as the picker. It would not look like a bug; it would look like their own screens refusing them. The manager app never calls the opt-in, so the token is invisible there whatever is in storage. |
| **`issueToken` has no `default` in the serializer.** | A default lands in the OpenAPI document, and `openapi-typescript` reads one as "the server always fills this in" and generates the field as **required** — which broke the manager app's build over a field it has no interest in. The view reads the absence instead. |

**`update_session_auth_hash` is now guarded on there being a session.** On a
token request it would cycle an empty session into existence and hand the phone
a cookie alongside its token. Changing a password on a phone keeps the token
working, which is the same courtesy the manager app already had: the device
doing the changing is not signed out by its own success.

Fourteen tests cover it, and the CSRF one is worth knowing about: DRF's test
client disables CSRF enforcement by default, so the picker tests run with it
**on**. Without that, a token path that wrongly demanded a CSRF header would
pass every test and then fail on every write from inside the native shell.

### Backend deviations

| Deviation | Reason |
|---|---|
| **BR-78 does not exist.** Doc 01 references it in prose (line 513) but has no rule row. Doc 01 defines **83** rules. | Dangling reference from a doc revision. |
| **`GET /me` is served from `picking.views`**, not `accounts.views`. URL unchanged. | Its payload is mostly picking state. Hosting it in `accounts` closed the cycle `accounts → picking → notifications → accounts`. |
| **`GET /health` lives in `config/health.py`.** | It probes the whole system. `common` must stay a leaf. |
| **`GET /stock` is served from `orders.views`.** | It needs reserved quantities from orders; `catalog → orders` would be a real cycle. |
| **`seed` lives in `integration`.** Command name unchanged. | It seeds users, catalog and orders. |
| **No sign-in throttle**, removed 4 September 2026. | One shared warehouse IP meant pickers locked each other out. See §3. |
| **Cache is the database, not in-memory.** | Unused since the throttle went, and kept: a shared counter across three gunicorn workers is the shape the next one will need too. |
| **Log rotation is not done in Python.** The JSON is Django's, the rotation is journald's. | Three gunicorn workers each holding a `TimedRotatingFileHandler` on one file race to rename it at midnight and lose lines. Cron commands, each a single process, set `LOG_FILE` and rotate their own. |
| **The admin is read-only, and `auth.Group` is unregistered.** | Admin writes bypass `services.py` and every rule in it. `Group` is unregistered rather than shown because BR-67 allows two roles and no third tier — a group granting `orders.change_order` would look like it did something and do nothing. |
| **HSTS preload is off.** | Preloading is submitted to browser vendors and hard to reverse. |

### Rules the documents did not cover

**A position that cannot be scanned — `BR-88`, added 23 August 2026.**

Raised by the user: a picker stands at a shelf, the goods are there, and the
barcode will not read. Before this there was no move to make. The case is
narrower than it first sounds — a picker who cannot find the product reports
*not found* (BR-15) and one who finds too few reports a shortage (BR-18), and
**neither of those needs a scan** — so what was actually missing was one thing:
right goods, right quantity, unreadable code.

**BR-03 said "no supervisor override" in as many words, and that sentence has
been amended rather than left to contradict this.** What keeps BR-03's substance
intact is that *no quantity is accepted from anybody*: the position closes at
`qtyRequired`, the picker's app has no control that types a number, and the
endpoint has no field for one. A manager authorises; they do not count.

The cost is that a unit leaves the warehouse with no scan behind it, so every
one of these carries a name, a time and a mandatory reason (a check constraint,
not just a service check), shows as a badge on the position, notifies the
picker, and is **counted on the dashboard for the day**. That count is not a
queue to empty — it is a number that should stay near zero. A run of them means
the scanner, the labels or the catalogue is failing and the warehouse is
working around it one phone call at a time.

**One product may have several barcodes at one pack size — BR-39, 23 August 2026.**

Raised by the user, and it overturned a rule that had been in the codebase from
the start: a unique constraint on (article, pack size), on the reasoning that a
product cannot have two different 12-packs, so a second one must be a typo.

The warehouse says otherwise. A manufacturer reprints a product with a new
barcode; the old stock stays on the shelf, mixed with the new and perfectly good
to sell, for **months**. Both codes are on real boxes and both have to scan. The
constraint refused the second one — and once the spreadsheet became the master
record, an import silently *deleted* it, which is worse: the remaining old stock
became unscannable and nobody would find out until a picker was at the shelf.

The constraint is gone and **an import never deletes a barcode**. What it
protected against — a typo inventing a code nobody will scan — is harmless,
because the invented code matches no box. The dangerous typo, a code belonging
to a *different* real product, is still caught by the primary key and reported
before the file is applied.

**One product may have several article numbers — BR-89, 23 August 2026.**

Also raised by the user: 1C renumbers products roughly every three to six
months, and the warehouse keeps boxes under the old number long afterwards.

The article is the join key (BR-60), so a renumbered product arrives as a
stranger — unreviewed, with no barcodes — while its codes stay on a number
nobody orders any more. What a picker saw was reproduced before building
anything: an order line naming the old number, a box on the shelf whose barcode
now belongs to the new one, and a red *wrong product* flash on goods that are
entirely correct. The position could not be completed at all.

A manager can now record that two numbers are one product. A box scanning as
either satisfies a line naming either, **in both directions**, and the
superseded number leaves the review and no-barcode queues. Claiming honours it
too: BR-61 asked whether *this article* had a barcode, and a renumbered one
never does, so its positions were blocked before a picker could even claim them.

**It does not weaken BR-03.** The two numbers are one product, recorded
deliberately by a manager and audited, because linking two genuinely different
products would let a picker scan the wrong thing and be believed. Cycles are
refused, an article cannot replace itself, and the link can be undone.

> **Narrowed on 25 August.** The paragraph above is what was built and it still
> stands for a *renumbering* — 1C replaces the number, the old one dies, stock
> drains over months. It was then also asked to cover a second case, one product
> **registered twice at goods-in**, and that was the wrong home for it: there
> both numbers live for ever, and a chain that has to be walked leaks into stock,
> reports and queues. `BR-92` handles that case instead, and needs no code at
> all — with brand and article as the key (`BR-90`), two registrations of one
> product have the same key and collapse on their own. `BR-89` keeps the
> renumbering and nothing else.

**The spreadsheet outranks anything added at a shelf — BR-46, 23 August 2026.**

Raised by the user immediately after the by-hand barcodes below, and it was a
real defect rather than a preference. A barcode a manager typed occupied the
article's pack size, so the spreadsheet row carrying that product's *real* code
was rejected — and because the import is all-or-nothing, **one manual entry
blocked the entire file from loading**. The stopgap beat the master record.

Now the file always wins, and `Barcode.source` (`file` / `by_hand` / `warehouse`)
decides it. That column is stored rather than inferred from `import_ref`, which
was the first attempt and was wrong: `import_ref` is `SET_NULL`, so deleting an
import record would have silently reclassified every barcode it loaded as
provisional and let the next file overwrite them.

Two things keep it honest. **Supersession is never silent** — the check report
names every hand-added barcode a file will replace, and marks the BR-69 ones,
because those are printed labels on shelves that stop scanning the moment the
file is applied and somebody has to go and remove them. And a hand-added barcode
the file does *not* mention **survives**, appearing on a "not in the file yet"
list on the barcodes screen: deleting it would take a working code off a product
and re-block the picker the manual entry unblocked. The catalogue export is the
way to clear that list, since it writes every barcode in the shape the import
reads.

**Two imported rows colliding is deliberately unchanged** and still rejects.
Neither is provisional, so the collision is genuinely ambiguous — a stale row or
a fresh typo, and nothing in the code can tell which. Worth revisiting if a
revised master file ever needs to change a barcode it previously set, which it
currently cannot do without the old row being removed first.

**Warehouse codes carry the pack size, and can be printed — BR-69, 23 August 2026.**

The code was `WMS-<article>`, one per product, which meant a product bought
loose and by the case could only ever have one label and the second pack size
stayed unpickable. It is now `WMS-<article>-<pack>`, which also puts the count
on the label where somebody holding a case can read it. **Codes issued before
this keep their old form** — they may already be printed on a shelf, and
rewriting one silently is how a working label stops working.

More importantly, **the app can now print them**. BR-69 always said these codes
are "printed and stuck on the product or the shelf", and nothing in the app
could produce one: a manager was handed `WMS-151776-1` on screen and left to
solve the rest. `/catalog/labels` lays them out as QR with the product name,
article and pack size, generated in the browser so nothing needs installing.

QR rather than Code128, per BR-69's preference and for a concrete reason: the
code contains letters and a hyphen, so EAN-13 cannot hold it at all, and
Code128 is a 1D symbol needing a sharp, level, well-lit shot — the one thing a
warehouse aisle does not offer.

**The sheet prints what you choose, not one of everything.** Raised by the user:
a warehouse needs twenty of one label — one per case plus spares — and none of
last week's. Each code has a copies box, nothing is selected until somebody
chooses it, there is a fill-a-sheet shortcut, and a running count says how many
labels and sheets before anything reaches the printer.

**A barcode added by hand — BR-61 and BR-69, 23 August 2026.**

Also raised by the user, and the same shape of gap. The catalogue's no-barcode
list showed a manager exactly which articles blocked a picker and gave them no
way to fix one: barcodes arrived only through the all-or-nothing spreadsheet
import, which is right for the annual catalogue and wrong for a single row with
somebody waiting. `POST /manager/articles/:article/barcodes` adds one, and
omitting the number issues the warehouse's own `WMS-<article>` code under BR-69
— which is **useless until it is printed**, so the screen says so instead of
reporting success. `DELETE` exists because a mistyped number is not harmless: if
the typo happens to be another product's real code, scanning that product counts
it as this one, silently and for ever.

**A mistaken flawed report — `not_flawed` added 22 August 2026.**

D-12 and BR-56 rule out every *disposal* route other than write-off. Neither
addresses a picker being **wrong**, and warehouse lighting plus a scuff that
looks like a crack will produce those. The only ways to clear a wrong report
were to write off good stock (deducting it from 1C if shelf-found) or to leave
it in the register for ever.

`not_flawed` is a **correction, not a disposal**, so D-12 still holds: nothing
leaves the warehouse, no stock moves, and 1C is told nothing — BR-30's deduction
happens on *write-off*, so an item never written off has nothing to give back.
The comment is mandatory, enforced by a check constraint. It has its own
`dismissed_at` / `dismissed_by` columns so an audit can never read as though
somebody wrote off stock they did not (BR-31). The two terminal states refuse
each other.

**And clearing the register was only half of it — `BR-93`, 3 September 2026.**

Raised by the user, and it starts from a fact about the floor that no document
had written down: **reporting damage means picking the unit up.** The picker
carries it to wherever damaged goods are kept. So a manager marking something
undamaged was clearing a screen — the unit stayed in that corner, sellable, on
nobody's list, and the only thing that would ever move it was somebody
remembering. Exactly the gap `BR-26`'s task was added to close at the counter,
one screen further along.

Clearing a report now raises a **return-to-shelf task**: any picker, no scan
(`BR-19`, `BR-49`), the same machinery the other four reasons use.

**The 1C half is not symmetric, and that is what took the thought.** A cleared
*customer return* is stock 1C does not know it has — the unit left the ledger
when it sold, and the picker calling it damaged meant no good return was ever
recorded — so shelving it credits 1C exactly as `BR-26` does. A cleared
*shelf-found* unit credits nothing: `BR-57`'s deduction happens on **write-off**,
and this item was never written off, so there is nothing to give back. Crediting
it would invent stock out of a manager's correction.

**Two reasons carry that decision, and there is no foreign key.**
`not_flawed_return` and `not_flawed_shelf` differ only in whether shelving
credits 1C. The source is known where the manager decides and gone by the time
the shelving is recorded, so a single reason would need `picking.services` to
read `FlawedItem.source` — and `returns` already imports `picking.models`, so
that import closes the cycle the whole app layout exists to avoid (§2's graph).
The decision is therefore made where the knowledge is and carried forward as
data. The link back to the register lives in the audit log, as `flawedItem` on
the task's `created` entry.

`CREDITS_ONEC_ON_SHELVING` in `picking/services.py` is a named set rather than a
chain of `or`, because **membership is the rule**. A reason added to
`ReturnReason` and forgotten there tells 1C nothing, which is the direction to
fail in.

The picker's screen shows **one sentence for both** — what separates them is
invisible to somebody carrying a bottle to a shelf, and inventing a distinction
they cannot act on is noise. What they do need, and now get, is that a cleared
report is in the damaged-goods area rather than at the counter.

**Driven on the running system**, per §11: both reports cleared from the
manager's register, both appearing on the picker's list with the right
quantities, both shelved — and the outbox holding exactly one
`stock_return_good` for the customer return and nothing at all for the
shelf-found unit.

**One more thing this changed, further down.** The movement report's flawed
column counted **every** report ever made, cleared ones included — so a unit a
manager had called sellable sat in an audit as damage, and after BR-93 it did so
while 1C was being told the same unit was back in stock. It now counts write-offs
and undecided reports only, and a cleared **customer return** is counted as
returned good instead, on the day it arrived. A cleared shelf-found unit is in
neither column: nothing came back from anywhere. Yes, this can change a figure
for a day already past — that is what a correction is for, and the alternative is
a permanent record of damage everybody agrees did not happen.

**The damage photo has to be taken, not chosen — `BR-97`, 4 September 2026.**

Raised by the user as a fraud question, and it is the right one. BR-29 has
required a photo since the first day. What it could not require is that the
photo be **of the thing in front of the picker** — and the register is what a
manager decides a write-off from, so a photo nobody can trust makes the whole
record decorative.

**The hole was `capture="environment"`, which is a hint.** Most phones open the
camera for it; some offer the gallery beside it; a browser is free to ignore it
entirely. Anywhere it was ignored, a damage report could carry last week's
broken bottle, or a bottle that was never broken. The comment beside it in the
old code even said the fallback to a file picker was *"what makes this testable
at a desk"* — a convenience for us that was a door for anybody else.

`PhotoCapture` has **no file input at all**. A live viewfinder, a shutter, and
the bytes drawn from a video frame into a canvas. There is nothing to attach
because there is nothing that accepts a file.

**What it does not claim**, and the documents say so rather than overselling it:
this is not proof. Somebody determined enough can photograph a screen. It closes
the easy door — two taps in a gallery — and leaves a picker having to do
something deliberate and physical instead. That is the honest description of
every control of this kind, and it is worth more than a control that claims to
be proof and is not.

**The camera lifecycle is copied from `ScanViewfinder`, deliberately not shared
with it.** Four defects in this app came out of camera start and stop ordering
(§5) and that file is where the fix lives; routing a second, simpler need
through it would put both back on one code path. The two are never mounted at
once — the steps holding them are exclusive — so what matters is that each
releases the camera on the way out, and both queue their starts and stops on one
promise chain to guarantee it. The camera is also released the moment the
shutter fires, because the still is what fills the frame afterwards.

**The rule is an absence, and absences come back by accident**, so
`photo-capture-has-no-file-input.test.ts` asserts it: no `type="file"`, no
`capture=`, no `accept="image/*"` anywhere on the photo path, comments excluded
so the prose explaining the change survives. Doc §1 lists `BR-84` as the other
rule of this shape; this one is checkable.

**What it costs**, stated where somebody will hit it: a damage report can no
longer be filed from a machine with no camera. The app is a phone app, so this
is the rule working rather than a regression — but it does mean the flawed path
cannot be walked at a desk without a webcam.

**Driven on the running system**, as far as the environment allows: the form
carries **zero file inputs** and one live `<video>`, the shutter turns the
viewfinder into a still and the button into *"take it again"*, the camera is
released at that moment, and the resulting JPEG reached the server and was
stored against the right product. **The frame itself could not be verified
here** — the browser used for driving substitutes a 2×2 dummy for any camera —
so the picture was blank. That last step needs a real phone, and it is the same
step the aisle test in §7a already has to cover.

**The phone stays signed in — `BR-96`, 4 September 2026.**

Raised by the user in the same breath as the password work, and the two are the
same complaint from opposite ends: pickers were typing a password every Monday
for no reason anybody could name. The app knew who they were and asked anyway.

**The week was an accident of reuse.** `issue_token` set the device token's life
to `SESSION_COOKIE_AGE`, which is Django's setting for a browser session — a
desk in an office that locks at night. A phone carried into the aisles every
morning is a different question and now has its own number:
`DEVICE_TOKEN_MAX_AGE_SECONDS`, ninety days. The manager's browser keeps the
week.

**It slides, and the interesting part is how much it is allowed to cost.**
`DeviceToken` carried an explicit note about why it had no `last_used_at`: a
write on every authenticated request means `/me` alone taking SQLite's single
exclusive write lock away from eight pickers' scans, every three seconds each,
and doc 02 §3.1 opens those transactions in IMMEDIATE mode. That reasoning is
still right, so the renewal is rate-limited to **once a day** — eight writes a
day for the whole warehouse — and costs at most one day of the ninety. The note
is honoured rather than overruled.

**Order matters, and there is a test for it.** The slide happens *after* the
expiry check and only for a token that passed it. The other way round, every
request would push the deadline back before anything looked at it and a token
could never expire at all.

**A long term is only safe because everything that should end a session still
does**, and none of it was touched: signing out, signing in anywhere else
(`BR-54` — a phone left in a locker must not still answer), deactivation
(`BR-86`), and a manager's password reset (`BR-95`). The user was asked about
shared handsets and said not to worry about it; the warehouse's phones are not
passed between people mid-shift.

**Driven on the running system**, per §11: signed in on the picker app, aged the
token by two days by hand, one visit put it back to the full term, and
twenty-five further requests wrote nothing at all. Then a sign-in elsewhere
killed it instantly, which is BR-54 still holding over a ninety-day credential.

**A way back in for somebody who has forgotten their password — `BR-95`,
4 September 2026.**

BR-85 made changing a password self-service and that is still the only way one
changes. **It has no answer for somebody who cannot sign in to use it**, and the
gap was total: no email, no phone number, no security question, and accounts
created by a manager reading a first password aloud. A picker who forgot theirs
on a Monday morning had no route back into the app at all — and the code said so
out loud, in a comment on `changePassword`: *"a manager cannot set somebody
else's password."*

**The route is the one that already existed for hiring.** A manager issues a
temporary password from the People screen and reads it out; the account is
unusable until the person replaces it at their next sign-in, which is
`must_change_password` — the same machinery `create_account` uses, reused rather
than rebuilt. Two people know the password from the moment it exists, and that
is fine for as long as it takes to type it once.

Four decisions inside it are worth keeping:

- **Both credentials are revoked**, unlike BR-85's self-service change, which
  deliberately keeps the device token alive so the phone doing the changing is
  not signed out by its own success. Here the person doing the changing is not
  the one holding the phone — the account is being reset *because* somebody
  cannot get in — so a live token would leave a lost handset answering as them.
- **A manager cannot reset their own.** Reaching the endpoint means being signed
  in, and a signed-in person has BR-85, which asks for the current password and
  so proves it is them. A self-reset is a way to change a password without
  knowing the old one, from a desk somebody walked away from.
- **The alphabet has no `I`, `O`, `0` or `1`**, and the eight characters come in
  two spoken groups — `K7FQ-M3XT`. This is read across a warehouse floor and
  typed on a phone, and those four characters turn "read it back to me" into
  three attempts.
- **The password is never in the audit log.** The row records that a reset
  happened, by whom, and when. Putting the password there would leave a readable
  credential in a table that outlives it.

**Both managers locked out is the one case a screen cannot answer**, and
`manage.py reset_password <username>` is it — deliberately requiring a shell on
the server, which is an access no attacker on the warehouse network has and one
that already implies reading the database. A recovery code mailed nowhere, or a
question about a first pet, would be a permanent weakness for a case that may
never happen. `django-admin changepassword` is not this: it prompts on a
terminal and leaves `must_change_password` alone, so whatever was typed over the
phone survives for ever.

**One defect, found by driving it.** The confirmation and the result started as
one dialog pair sharing one state and one close handler — and `Modal` fires
`onClose` for a dialog closed *programmatically*, not only for one somebody
dismissed. So the instant the password arrived and the confirmation closed
itself, its own handler wiped the password that had just been put on screen. It
flashed and vanished, and there is no way to ask the server for it again. They
hold separate state now, each carrying the person it is about.

**Driven on the running system**, per §11: reset from the manager's People
screen, the temporary password read off the dialog, signed in with it on the
picker app, met the forced change immediately, set a new one, and landed on the
orders list.

**The sign-in throttle is gone — 4 September 2026.**

Doc 04 §9 specified ten attempts per IP per fifteen minutes, and §5 records the
work it took to make it actually fire. The user hit it themselves and asked for
it removed outright: *"no matter how many tries stop blocking the log in"*.

**The reason it was wrong here is the IP.** the client's warehouse is on one
connection, so every picker's phone and both managers' desks are the same
address to the server. The counter was therefore shared by ten people who have
nothing to do with each other: eight pickers fumbling a password at the start of
a shift locked *each other* out for a quarter of an hour, with the only recovery
being to wait. The attacker it was written for is on the far side of a LAN-only
deployment (doc 02 §11) and was never the one it caught.

What is left standing: Argon2, the password validators, `BR-54`'s one live
credential per person, and `BR-86`'s deactivation. What is gone is the counter,
and the four tests that asserted it are replaced by two asserting that twenty
wrong passwords in a row still leave the twenty-first correct one working.

**No barcode to scan — `BR-94`, 3 September 2026.**

Also raised by the user, and it is a fact about the goods rather than about the
software: **accumulators arrive unlabelled.** the client will print its own codes for
them (`BR-69`) and "will" is not a plan for a customer standing at the counter
with a battery.

`BR-61` refuses to let a product with no barcode be **picked**, and that stays.
Picking promises the box in the hand is the box on the order, and only a scan
keeps that promise. **Taking something back promises nothing about goods going
out**, so the same refusal there does not protect anything — it just means the
unit is never recorded. Under the viewfinder there is now a way to name the
product instead.

**From the catalogue, never typed.** The picker types and picks a row; the record
carries the product a scan would have written. A free-typed "accumulator" is a
row no report can add up and no manager can trace to a product, which is the
whole reason this is a search and not a text box — and it is exactly what the
user asked for: *"so that the name is same as we have in the system"*.

**Every word narrows it, and the old matcher could not do that.** `mobil 10`
searched for that literal string, and the catalogue spells it `MOBIL - 10W40 -
…`, so the second word made the result **empty** rather than smaller. Every
product name is punctuated like that, so this was not an edge case. The matcher
is now one function in `catalog/services.py`, shared with the manager's
catalogue search, which had the same bug and nobody had hit it.

**And the search found a shipped defect.** `/returns/identify` was sending the
composite key `MOBIL~151776` in a field named `article` and no `brand` at all —
the fifth instance of the leak §1 records being fixed on four endpoints, on the
one they missed. It survived because the returns screen both *displayed* that
field and *posted it back*, so splitting it looked like work rather than a fix.
The response now carries `key`, `brand` and `article` separately. It matters more
on this path than on any other: two brands stamp the same part number on
different parts (`BR-90`), and where a barcode decided which, a picker choosing
by name has only that line to go on.

**Driven on the running system**, per §11: `აკუმულატორი` offering five products,
`აკუმულატორი 74` narrowing to two, `varta 60` to two — Georgian names and Latin
brands both — then a barcodeless VARTA recorded as a good return with its
shelving task raised, and another recorded flawed with a photo and a comment
through the shelf-found path.

**One bottle, two barcodes — `BR-39` widened, 8 September 2026.**

Raised by the user while checking the walk-through sheet, and it is the third
time a fact about the floor has arrived this way. **A manufacturer reprints a
bottle with a new barcode, and the old bottles stay on the shelf beside the new
ones for months.** Both are real, both must scan, and neither has a different
pack size to tell it from the other.

The scanning half was already right and had been since BR-39: `Barcode.Meta`
carries an explicit argument for why there is **no** unique constraint on
(article, pack size), and `test_a_product_may_carry_two_barcodes_for_one_pack_size`
proves it. **The file that is supposed to be the master record could not write
it down.** One row per code meant the second row repeated the article and the
multiplier, and `DUPLICATE_MULTIPLIER_IN_FILE` refused it as a probable typo. So
the database allowed the case, the warehouse had the case, and the only way in
was a manager adding codes by hand one at a time.

**The barcode cell now takes a list**, and the shape of the sheet changed with
it: one row per product **and pack size**, not per code. Four decisions inside
it are worth keeping.

- **The multiplier is why a list works at all.** It belongs to the row, so codes
  sharing a cell must share a pack size — a bottle and a case cannot, because
  one number cannot mean both 1 and 12. That is not a limitation to work around;
  it is the thing that keeps the row unambiguous.
- **A space is not a separator.** Comma, semicolon and a line break are. A code
  typed with a stray space in the middle is *one wrong barcode*; splitting on the
  space turns it into two wrong barcodes and reports neither, and the failure
  then surfaces at a shelf. Left whole, it is odd enough that somebody looks.
- **The two-row rejection is kept, and reworded to name the fix.** It still
  catches a mistyped pack size — a case of twenty entered as a single — which is
  the error that would otherwise have a picker scan a case and count one. What
  changed is that somebody who meant the reprint case is now told which cell the
  second code goes in.
- **Export had to change in the same commit or the round trip broke**, on
  exactly the case being added. Two codes for one bottle exported one per row
  come back as two rows carrying the same article and multiplier — which the
  import refuses. The file this system produced would have been a file it could
  not read. They share a cell on the way out too, and a test walks the round
  trip rather than asserting the two halves separately.

**The upload hint on the manager's screen was also wrong**, and had been since
BR-90: it listed five columns and did not name `ბრენდი`, which is mandatory and
rejects the row when blank. Found while adding the sentence about commas.

**Not driven on the running system**, and that is worth stating plainly rather
than implying otherwise: this is import and export, both covered end to end by
tests including the round trip, and no screen behaviour changed beyond one hint
string. §11's rule is about screens, and a manager uploading a real file is
still the check that has not happened.

---

## 4. How this codebase is verified

Five techniques. A new session should keep using them.

### 4.1 Rule-named tests

Doc 02 §13: *"A rule with no test is not implemented."* Every rule has a test
named `test_brNN_...`. To audit:

```python
defined = re.findall(r"^\| \*\*BR-(\d{2})\*\*", doc01, re.M)
named   = re.findall(r"def test_br(\d{2})", all_tests)
```

### 4.2 Mutation testing ("sabotage")

`Backend/tools/mutate.py` disables one guard at a time — turning
`if <condition>: raise ...` into `if False:` — and runs the whole suite. **A
guard whose removal keeps the suite green is a rule nobody is testing.**

Score: **43 of 45 caught.** The two survivors are unreachable defence-in-depth
and each has a test recording why.

**Known limitation:** it only mutates `if …: raise` patterns. Modules that are
mostly aggregation (`reports`) score meaninglessly well; sabotage their
arithmetic by hand instead — that is how two real report bugs were found.

### 4.3 Invariant sweep

`tests/test_warehouse_day.py` plays a full day — several pickers, 1C changing
its mind mid-pick, discrepancies, returns — then asserts twelve states that must
never exist, plus a conservation law: **every unit scanned is either counted
toward the order or queued to go back on the shelf.**

Note `qty_picked` is deliberately *not* the sum of the scans. When 1C reduces an
order below what is already collected, the count is clamped and the surplus
becomes a return-to-shelf task; the scan rows stay, because they are the true
record of what left the shelf.

### 4.4 Reliability checks

The suite runs in random file order, reverse order, and repeatedly.
Order-dependence and timing-dependence are both real risks here.

### 4.5 Generated contracts that fail the build

Doc 02 §3.4: *a field renamed on the server must break the frontend build.* Three
artefacts are generated from Django and committed:

```bash
cd Frontend && pnpm types:sync    # re-derive all three from Django
cd Frontend && pnpm types:check   # fail if any is stale
```

| Artefact | Guards |
|---|---|
| `shared/src/types/openapi.yml` | The API contract |
| `shared/src/types/api.d.ts` | The TypeScript the screens compile against |
| `shared/src/types/error-codes.json` | Doc 05 §1: **every domain error code maps to a designed state** |

`errors.test.ts` asserts the presentation map covers every code in the catalog.
Both guards have been proved by sabotage — adding a code to Django, and
hand-editing a generated file, each fail as intended.

#### The contract turns a dead backend field into a promise

**A generated contract publishes what the server *declares*, not what it ever
sets** — and the guard above cannot tell the difference. `Rejection.boundTo` was
declared on a dataclass and a serialiser, never assigned by any code path, and
`spectacular` published it into `openapi.yml` **as a required field**. From
there `openapi-typescript` made it a guaranteed key on the generated type, and
every consumer of that contract — the manager screens, and anyone at the client
generating a client from it — was told a value would always be present. Two
translations and a badge on the barcode screen were written against it, and a
column of the downloadable rejections CSV was reserved for it. It was `null` in
every response the server has ever sent.

Nothing here failed. `types:check` passed the whole time, because the contract
matched the code exactly; the code was what was wrong. **This is the class of
defect the generated pipeline cannot catch by construction:** it verifies that
the published contract agrees with the declarations, and a field nobody assigns
is a declaration like any other. The check that would have caught it is the one
in §4.3 — an unassigned attribute is dead code, and it is worth the invariant
sweep looking for dataclass and serialiser fields with no writer.

**A related surprise, and it is benign.** The first `types:sync` after the
backend has moved ahead produces a diff far larger than whatever change prompted
it — on 1 September 2026, removing one field produced **+56 lines in
`openapi.yml`** — because the run also publishes every backend change committed
since the last sync. Nothing is being invented; the contract is catching up.
Read the diff, but do not go looking for a bug in it.

**Declare enums as `ChoiceField`, not `CharField`.** A bare `CharField` becomes
`string` in the generated types and accepts any key at all — which is how a
screen keyed its status labels off the wrong enum entirely and compiled cleanly.
`PositionRow.status`, `department` and `FlawedItem.status` are now enums, and the
lookups are `Record<Union, …>` so a missing case fails the build. **Order status,
priority and channel are still loose `CharField`s** — tighten them when touching
those screens.

---

## 5. Bugs found, and how — and what each screen decided

Recorded because the pattern matters more than the list: **most were silent**,
and most were found by *using* the thing rather than by reading it.

The later entries interleave two things on purpose. Each picker screen has a
section covering both what it decided and what building it broke, because in
practice they were the same conversation: the design questions worth recording
were almost all raised by a defect somebody hit while driving the thing. Reading
a screen's section end to end is the fastest way to understand why it looks the
way it does before changing it.

**One theme dominates and is worth knowing up front: the scanner.** Every bug in
it was lifecycle — when the camera starts, when it stops, how many exist — and
none was the decoding or the rule. A double-counted bottle, a camera that never
appeared, a barcode that could never be scanned twice, and a barcode blocked for
ever: four defects, one cause each, all in the same fifty lines.

### Protections that were configured and did nothing

| Bug | What was wrong |
|---|---|
| Sign-in throttle never fired | Subclassed `ScopedRateThrottle`, which reads its scope from the *view*; finding none it returns `True` for every request. And `"10/15min"` is unparseable. |
| Password rules were decorative | `AUTH_PASSWORD_VALIDATORS` was configured but `validate_password` was never called. `12345678` was accepted. |
| `X_FRAME_OPTIONS` was inert | The middleware was not installed, so the header was never sent. |
| Throttle counter was per-process | No `CACHES` configured — three gunicorn workers, three times the real limit. |
| Health check always reported `degraded` | Raw SQL with `?` placeholders and a bare `except` swallowing the `TypeError`. Never worked. |

### Correctness

| Bug | What was wrong |
|---|---|
| Push would have frozen the warehouse | FCM delivery ran *inside* the transaction, holding SQLite's exclusive write lock. Now deferred with `transaction.on_commit`. |
| A 500 on unknown ids | `Article.DoesNotExist` escaped unhandled. |
| The float guard could not reach the wire | `order_from_payload` called `str()` on money before the float check could see it. |
| `seed --with-catalog` crashed on a second run | Barcodes built from Python's `hash()`, which is salted per process. |
| Deleted orders counted in the report | An order 1C cancelled after completion still appeared in sales figures. |
| Return-to-shelf units counted as sold | Overstating every report. |
| `createsuperuser` crashed | Wrote an empty role, violating BR-14's check constraint. |
| Production booted with the dev `SECRET_KEY` | Sessions and CSRF tokens all forgeable, silently. Prod now refuses to start. |

### Found by signing in and using it — module 11

These are the ones a test suite of 600 did not catch.

| Bug | What was wrong |
|---|---|
| **Signing in twice from one browser returned a bare 400** | BR-54 deletes the session named on the user record. When that is the session the current request arrived on, the row is gone before `SessionMiddleware` saves it. Every existing BR-54 test used two fresh requests, where the two are never the same object. |
| **Changing your password signed you out** | Django derives a session auth hash from the password. The person landed back on the sign-in screen the instant they succeeded, which reads as the change having failed. Fixed with `update_session_auth_hash`. |
| **`/me` was polled every three seconds while signed out** | The session provider mounts app-wide, so the login screen polled forever — and guaranteed a request in flight at the moment somebody submitted the form, which is what made the bug above easy to hit. |
| **A new hire kept the password their manager typed** | `create_account` never set `must_change_password`, so every account created through the manager screen kept a password two people knew. The form's own hint said otherwise. |
| **Raw identifiers on screen** | `blocked_not_found` shown to a Georgian manager. The status map was keyed by `DiscrepancyType` values where `PositionStatus` values were needed — see §4.5. |
| **Two validation messages ran together** | Django's password validators return a *list*; stringifying it joined them with a bare comma. |
| **A 304 would have blanked a polled screen** | The API client resolved "not modified" to `null`. Unreachable through browser `fetch`, which answers conditionally from its own cache — it matters for the native build. |
| **Duplicate forwarding** | One discrepancy forwarded **58 times** with an identical comment: 83 outbox events for three problems. BR-87 says re-forwarding is for an **edited** comment; the code honoured the second half and ignored the first. Now refused, with the button disabled in that state. |
| **Every colour in the shared UI was missing** | Tailwind 4 discovers classes by scanning source files, starting from the project holding the stylesheet — and skipping `node_modules`, where the `@wms/shared` workspace link lives. So any class used *only* in `shared/src/ui/` was absent from the built CSS. It failed **asymmetrically**, which is what hid it: `bg-sky-700` worked because the sidebar uses it too, `bg-red-700` did not. The write-off button rendered white-on-nothing and read as *a button with no label* — reported twice as a missing button before the cause was found. Every `Badge` tone was flat as well. Fixed with `@source` in both apps' `globals.css`, guarded by a test that fails if the line is removed. |
| **"Full name" as a column header over product names** | The positions table reused `pickers.fullName` from the people screen because the words happened to fit the layout. A label borrowed from another screen ends up describing the wrong thing; the key is `orders.item` now. |
| **A "grouped" chip on every distributor order** | BR-50 assigns a group key to *every* distributor order whether or not anything shares it, so a chip driven by `groupKey` appeared on all three orders in a warehouse where none was grouped. The row now carries `groupOrderNumbers`, batched at one query per page. |
| **A chip that counted instead of naming** | The first fix showed "2 orders grouped", which is unambiguous with one group on screen and useless with three — every row reads identically, and the only way to tell which pairs belong together is to hover each one. A tooltip is a poor place for the answer: invisible on a touchscreen, skipped by a keyboard. The chip now **names the other orders** (`ერთად: 81500, 81501`), truncating past two with the full list on hover. Raised by the user before it reached a warehouse. |
| **A cascading render on every mount** | The language provider read `localStorage` in an effect and set state synchronously. Rewritten around `useSyncExternalStore`, which also made two tabs stay in the same language. |

### The collection screen — 23 August 2026

Doc 05 §2.7's three tabs: scanning, *cannot find it*, *not enough*. Between them
they are every outcome a picker at a shelf can have, and the last two end the
position and free them (BR-15, BR-18).

**The scanner sits behind `ScannerProvider` from its first commit** (doc 02
§3.5), with two implementations: Chrome's own `BarcodeDetector`, and ZXing
behind it. The fallback is not theoretical — `BarcodeDetector` is absent from
desktop Chrome on Windows and from Firefox and Safari entirely, so without it
the screen cannot be opened on the machine it is being reviewed on. Doc 02 §9.2
names `CapacitorMLKitScanner` as the third, and adding it is a new file here
rather than a change to any screen.

**Every symbology is enabled, at the user's instruction and for a concrete
reason.** BR-69's warehouse labels are QR codes holding `WMS-151776-12` —
letters and a hyphen, which EAN-13 cannot encode at all — so a scanner
configured for the retail catalogue alone would silently never read one, and it
would look like a broken label rather than a missing line of configuration.

**BR-72 now has tests**, and they are why `picker/` has a test suite at all. The
rule looks like it needs a camera and a stopwatch; it does not, and pulling the
cooldown out as arithmetic over a barcode and a timestamp made it testable in
milliseconds.

Writing those tests settled a real ambiguity in the rule. The cooldown window is
measured **from the last time a code was seen, not from the last time it was
counted** — a box held in frame keeps pushing its own window forward, so it is
one scan for as long as it is there. Measuring from the last accepted scan
instead would make a bottle left on the counter count every 1200 ms, silently,
in the exact direction BR-40 exists to prevent. The cost is the other way round
and visible: a picker presenting two identical bottles faster than the window
sees the counter not move, and presents again.

#### Three bugs, all found by driving it

| Bug | What was wrong |
|---|---|
| **The sheet was destroyed by its own success** | Completing a position or reporting a discrepancy releases the picker, so `me.heldPosition` goes null on the next read — and the parent, which rendered the sheet only while a position was held, unmounted it mid-flash. The green "12 / 12" and BR-75's *"put 4 units back on the shelf"* both vanished before anyone could read them, which makes the re-shelving instruction useless exactly when it matters. The sheet now says when it is closing under its own steam; a position taken away *without* that is a manager's force-release (BR-06) and still closes it at once. |
| **The screen underneath went stale** | Reporting a shortage voided the scans and released the picker correctly, and the order screen behind the sheet went on showing the position as held — with a lock icon and the picker's own name on it, which reads as a colleague having taken it. The sheet was refreshing `/me` and nothing else. |
| **Feedback waited on the network** | The flash and the count were behind three cache invalidations, so every scan felt like a round trip — which is how a scanner gets described as slow. Both are now immediate, and the count comes from the scan response, which is the *server's* number and strictly newer than the last poll, so doc 05 §5's "never an optimistic count" still holds. |

**BR-75's warning is driven by that same freshest count**, not by the polled
one. A picker who scans four bottles and switches straight to the shortage tab
can arrive before the poll — and would have been shown no warning at all, then
voided four units with no instruction to put them back.

#### The bug a real bottle found — 23 August 2026

The user scanned an actual bottle and it counted **twice**, without the bottle
moving. BR-72 was not wrong; the scanner's lifecycle was.

`ScannerProvider.start()` is asynchronous, and `stop()` during startup stopped
nothing — there was nothing to stop yet, so the camera that finished opening
afterwards ran for ever. React invokes effects twice in development, which makes
that not a rare race but **what happened on every mount**: two cameras decoding
the same bottle through two independent cooldowns. A gate cannot collapse a
duplicate it never saw.

Both implementations now carry a `stopped` flag checked after every `await`, so
an instance torn down mid-startup releases the camera instead of leaking it.

**That fix then broke the camera outright, which was the other half of the same
mistake.** The `<video>` element is a single shared resource. Once the first
instance stopped itself properly, its teardown cleared the element out from
under the second — so nothing appeared at all, on a machine where permission had
already been granted. Two scanners cannot own one video element, whichever way
round the failure lands.

React does not wait for a cleanup before running the next effect, so the
ordering had to be built: every start and every stop is queued onto one promise
chain, making the sequence **start → stop → start** instead of two overlapping
starts. It costs a visible flicker in development and nothing in production,
where the screen mounts once.

**And the screen keeps a gate of its own.** The cooldown belongs in the provider
(doc 02 §9.2) and it is still there; this is a backstop, added because the
consequence of the *next* lifecycle bug is a unit of stock that left the
warehouse without existing, and one gate between a camera and the count is a
single point of failure for a rule that expensive.

Worth recording from the same session: **ZXing read the barcode mirrored**, held
up to a laptop webcam. Nothing was done to make that work, and nothing should
depend on it, but it is one less thing to worry about in an aisle.

#### BR-72 after a real bottle — the numbers changed twice

The rule is unchanged. Its implementation was wrong in both directions before a
bottle settled it, and the shape it ended up in is worth recording because doc
02 §9.2's single number turned out to be two.

**A gap, not a cooldown.** What ends a presentation is the code leaving the
camera's view, so the clock runs from the last time it was *seen*, not the last
time it was counted. A bottle held in frame is one scan for as long as it is
there. Measuring from the last accepted scan instead makes a stationary bottle
tick upward on a timer — silently, in the direction BR-40 exists to prevent.

**600 ms, not doc 02's 1200.** At 1200 the same barcode could not be presented
twice in a row at any realistic speed: the gap has to be that long with the code
*completely* out of view, and a hand does not move that slowly. In practice only
showing a different barcode cleared it, which makes scanning ten identical
bottles impossible. Found by the user, with a bottle.

**Plus a 1500 ms floor between two counts of the same code**, which the user
asked for as "a rest after each scan". It covers what the gap cannot see: the
decoder losing the code for a moment while the bottle is still in the picker's
hand. The gap lapses, and without the floor the same bottle counts twice.

The two are an **AND** — away long enough, and far enough from the last count.
A *different* barcode is held back by neither, because BR-39 lets units and
packs of different products mix freely inside one position.

**The floor is 1500 rather than the 3000 suggested, and the reason is
throughput.** It is a hard ceiling on how fast a position can be filled: at
three seconds a 24-unit position needs at least 69 seconds of enforced waiting,
at 1.5 it needs 35, against a picker's natural rhythm of two to three seconds a
bottle — which neither number obstructs. Both are single named constants in
`scanner/types.ts` and the aisle test is what should settle them.

**Every format is now named explicitly, and the sampling is five times denser.**
`TRY_HARDER` is on, and ZXing's 500 ms scan interval is down to 100 — that one
is not cosmetic either, because a gap measured between sightings half a second
apart is too coarse to tell "moved away" from "not looked at yet".

#### A barcode that scanned once and never again — the camera was in a loop

Reported by the user: a code that had been scanned once could not be scanned
again, whatever was shown in between.

The cause was not the gate. **The camera was restarting in an endless loop.**
`useMutation` returns a new object on every render, so the callback closing over
it changed identity on every render — and that callback is a dependency of the
camera effect, which calls `setCamera` on success, which renders. Start, stop,
start, for as long as the screen was open.

That produced the symptom through the backstop gate on the screen. Every restart
reset the *scanner's* own gate, so the same code was accepted again and again in
a continuous stream, and each of those arrivals looked to the screen's gate like
the presentation still going on. Its window never closed.

Two fixes, and the second is the more interesting one:

**The callback is stable now**, reaching the mutation through a ref, so the
camera starts once per screen rather than once per render. Verified by counting
`getUserMedia` calls: one in eight seconds, where before it was a stream.

**The screen's gate is a floor only, with no gap.** A gap answers "is this code
still in front of the lens", and answering that needs *every* sighting. The
screen's gate sits downstream of the scanner's and sees only the reads that
already got through — it has no idea what the camera is looking at in between,
so a gap there was always meaningless and became actively harmful the moment
reads arrived in bursts. Downstream, only "not twice within 1.5 seconds" is a
statement that gate can honestly make.

#### 8-digit barcodes, and two things worth knowing before printing anything

The user reported EAN-8 would not read. Chasing it produced a decoder test —
render a barcode as pixels, decode it through the **same** hint object the
running scanner uses — and three findings, of which only the first was a defect.

**EAN-8 was absent from ZXing's default format set.** Fixed, now covered by that
test so it cannot silently drop out again, and confirmed reading by the user off
a real box.

**EAN requires a quiet zone, and no camera recovers one that is not printed.**
The rendered code decodes with 7 modules of white margin either side and fails
with 3 — which is roughly what a label printed tight to its own edge gives. That
is a property of the symbology, not a defect, and it is the answer to "the
decoder is fine, so why will this box not scan". The fix is physical: more
margin, or a lighter background behind the label.

**The seeded barcodes are not real barcodes, and this would cost somebody an
afternoon.** `seed --with-catalog` generates plausible-looking numbers, and they
are perfect as database values — every rule about resolving a code to an article
works on them. But `4620000000012` is thirteen digits with the **wrong check
digit**, and the pack-size codes like `46298836011` are eleven digits, which is
not an EAN length at all. **No scanner will ever read one, however good the
camera.** Testing a physical scan needs a code off a real product, added through
the manager's barcode screen.

The camera also asks for 1920×1080 rather than 1280×720 now. More pixels across
each bar is the one lever available for a tightly printed label that does not
involve reprinting it.

#### Not yet verified, and only the user can

**The camera works, and the user proved it** — a real bottle, a laptop webcam, a
green flash. What that immediately found was the double-count above, which no
amount of reading would have.

Still unverified: **a phone**, and everything about an aisle — EAN-13 on a
curved bottle under warehouse lighting, at the distances and angles a picker
actually works at. Doc 02 §10 has always required that test in week 2 and
nothing here replaces it. Note that a phone needs a **secure origin** for the
camera: a plain `http://192.168.x.x` address is refused by the browser and looks
exactly like a broken scanner.

### The Georgian review, built rather than typed — 24 August 2026

Doc 02 §5.7 has asked for this since the beginning: *a Georgian speaker must
review the warehouse vocabulary before launch.* The reason is not politeness —
**a literal translation of "position" or "claim" gets the app mocked on the
floor**, and an app the floor mocks is an app the floor works around.

`manage.py export_vocabulary --xlsx ../Docs/vocabulary-review.xlsx` builds the
review. Re-runnable, so it can be regenerated after corrections land and read
again.

**The list had to be built, because the words live in four places nobody would
check together**: the app's dictionary, the server's error catalogue, the labels
on the enums, and notification texts written inline in service code. A list
missing one of them gets every screen reviewed and leaves a push notification in
whatever the last developer guessed. 430 strings from the app, 232 from the
server.

**Parsed, not grepped.** The backend strings come from an AST walk that skips
docstrings, so this codebase's many comments mentioning `ზეთები` never reach the
reviewer as something to correct. `fake_onec.py` and `seed.py` are skipped
outright: their Georgian is product names, customers and drivers, and a reviewer
correcting `MOBIL - 05W40` would be correcting 1C.

**Three things it works out on its own**, so the reviewer's attention goes where
it matters instead of reading 450 strings evenly:

| Sheet | What it does |
|---|---|
| **1. სიტყვები** | The recurring words, each with three real sentences it appears in. The examples are the point: a bare frequency list puts `არის` next to `შტრიხკოდი` and leaves the reviewer to work out which is a word of the trade. It also marks the words that came from the client's **own documents** — `არტიკული`, `ცალი`, `მძღოლი` — where the document wins over anything chosen here. |
| **4. შესამოწმებელი** | Where the app disagrees with itself: one English word rendered two ways, or one Georgian word doing duty for two English ones. Twelve found. Each names the variants **and where each is used**, because half are not defects — `აგროვებთ` and `აგროვებს` are "you" and "they" — and only the key says which half. |
| **0. დაწყება** | What is being asked, in Georgian. Without it a reviewer reads evenly and corrects spelling, which is not the risk. |

The twelve include at least one worth a decision rather than a correction:
**`განყოფილება` is used for both "department" and "team"**, which doc 01 keeps
apart — a department is an attribute of an article, a team is a group of people.

Three tests cover it, and they check the things that fail silently: that every
one of the four sources is reached, that data is left out, and that the
disagreement check is actually running — a sheet with nothing flagged looks
identical to a comparison that is not happening.

### Two gaps a manager would have found — 24 August 2026

**How much went out unscanned.** BR-88 lets a manager close a position that
cannot be scanned, and those units count as sold — correctly, they did leave the
warehouse. But the report could not answer *"how much of last month went out
without being scanned"*, and somebody was always going to ask. The figure is on
the screen, in the spreadsheet and on the printout, in all three because a
number that exists in one and not the others is how a manager comes to distrust
all of them — this report has already been caught by a count and a list
disagreeing.

**Shown even at zero, deliberately.** It is not a queue to empty; it is a number
that should stay near zero, and a figure that only appears when it is bad is a
figure nobody learns to read. A run of them means the scanner, the labels or the
catalogue is failing and the warehouse is working around it one phone call at a
time.

Adding one line to the spreadsheet's summary broke three tests that named row 11
outright. They find the revenue table by its header now — the landmark that does
not move for reasons unrelated to what those tests are about.

**And the manager's view of one person** — doc 05 §3.7, which until now was a
dialog showing twelve months and nothing else. That was the right answer to the
question the user asked at the time and never the whole of §3.7.

**What is deliberately absent from it is the point.** Doc 01 §14 is explicit:
BR-03 makes a wrong pick impossible, so a mis-pick rate reads **zero by
construction**. On a screen it would tell a manager their warehouse is flawless
and their pickers beyond question — a lie the system's own design produces. It
is not there, and **the screen says why**, so its absence is not noticed later
and "fixed".

What is there is the three signals doc 01 §14 says carry information:

| Signal | Why it is the one that means something |
|---|---|
| **Problems reported**, over the same today / week / month windows as the positions above | Side by side they make a sentence a manager can act on — "eleven positions today, two problems" — where either number alone makes none. |
| **Time per position**, median over the last 50 | Measured from the claim to the completing scan. Median rather than mean: one position picked either side of a lunch break would drag an average somewhere meaningless and keep it there for fifty more. |
| **Fastest**, and it is the uncomfortable one | R-12: every bottle of a product carries the same barcode, so seven scans of one bottle produce exactly the same data as seven bottles. Implausibly fast is the **only** detectable signal there is. It is a prompt to go and look, never a verdict — a one-unit position genuinely is quick. |

Manually completed positions fall out of the timing on their own, since nobody
scanned them.

`/people?id=4` rather than `/people/4`, for the same reason a single order is
`/orders?id=10002`: a static export can only emit pages it can name at build
time, and account ids are not knowable then.

Two smaller things fixed on the way: `IssueType` was a **hand-written** union in
the API client, duplicating a generated one — it points at the generated type
now, so a third kind of problem breaks the build rather than being silently
unhandled. And `DiscrepancyType` is exported from the generated types under the
name the business uses.

**Driven against the running backend** at 1440 px, in both languages, on real
data: QA Picker's four positions this month, one shortage reported, a median of
7 minutes 15 and a fastest of 1 minute 46. No contrast failure. `qa-manager` was
reopened to reach the manager's side and closed again.

### An app on the home screen — 24 August 2026

Doc 05 §2.1 and §7. The picker app installs to an Android home screen from the
browser, with no store involved. Four files: `app/manifest.ts`, `public/sw.js`,
and three icons.

**Three manifest fields are functional rather than descriptive.**
`display: "standalone"` drops the browser chrome, which is about 15% of a
phone's height — height doc 05 §2.2 spends on a 72 px primary action sitting in
the bottom third. `orientation: "portrait"` stops the screen turning because a
wrist did, with a four-litre bottle in the other hand. And `id` pins the
installed app's identity: without it a browser derives one from `start_url`, and
changing that later installs a *second* app beside the first rather than
updating it.

**The service worker's job is narrow: make the app open when the network does
not answer.** Without it a picker taps the icon and gets the browser's error
page — no app, no explanation. With it the shell loads and the offline banner
above does the explaining.

Three rules keep it from becoming a liability, and the first is the one that
matters:

1. **It never caches `/api/`.** D-3 makes the server the only authority on who
   holds which position, and a cached order list handed back as though it were
   live is exactly how two pickers come to believe the same item is theirs.
2. **It never touches `/manager/`.** One origin in production — picker at the
   root, manager under `/manager/` — so this worker's scope covers both, and
   only one of them asked to be an app.
3. **No `skipWaiting`.** A new version installs quietly and takes effect next
   time the app is opened. Swapping the code under somebody halfway through a
   pick is worse than running yesterday's build until they close it.

**The icons are placeholders**, drawn by `picker/scripts/make-icons.py` — the
logo's shape rather than the artwork, because the artwork is still not in this
repository. Replace the three PNGs in `public/` when the client supplies it; nothing
else changes. The script is run by hand from the backend's environment, which is
the only Python here with Pillow in it.

**What could not be verified from this machine, and where it belongs.** The
in-app browser pane **refuses service worker registration** — "an unknown error
occurred when fetching the script", with the file served at the correct content
type over a secure origin. Everything either side of that was checked instead:
the manifest is exported and linked, the icons are exported, the worker's source
parses, and its caching rules are exercised directly in tests by running the
file against stubs and asserting what it does and does not answer for. **Whether
a phone offers to install it is a device question**, and it belongs with the
aisle test in §7a, which is on the same phone in the same week.

Worth keeping: **the registration failure was silent** — the first version
swallowed the reason, and the only evidence was that nothing happened. It logs
to the console now. Browsers refuse for reasons worth reading: an insecure
origin, a wrong content type, a webview that does not allow workers at all.

### The offline banner — 24 August 2026

Doc 05 §5 and doc 02 §9.1, and the last functional gap in the specification.
D-3 makes the network a hard requirement — only the server can enforce
one-picker-per-position, so there is no offline picking to fall back on — which
makes **saying so** the entire feature. Until now the app answered a dropped
connection by doing nothing visible: buttons that appeared to work, a list that
quietly stopped updating, and no way for a picker to tell a dead app from a slow
one.

**Reachability is derived from real requests, not from `navigator.onLine`.**
That flag reports whether the device has *a* network, not whether this server is
reachable: it is `true` on warehouse Wi-Fi whose uplink has dropped, and on a
captive portal. It is trusted in one direction only — `false` genuinely means no
network — and otherwise the evidence is whether requests are arriving. Every
request in both apps goes through `request()`, which is the one choke point that
reports in, so **one success anywhere clears the state**.

**The banner actually retries, which is what ვცდილობთ promises.** A banner that
claims to be trying while nothing is in flight is a lie, and the sign-in screen
is where that would have shown: nothing polls there, so without a probe of its
own the banner would never clear and the sign-in button would stay disabled for
ever. It probes `/api/health` — no session needed, tiny fixed body — on a 2 s,
5 s, 10 s, 30 s ladder.

**Every action button disables while the server is unreachable**, and the rule
is in `Button` rather than at forty call sites: `primary` and `danger` are this
codebase's two action colours, so anything that changes state on the server
wears one of them. `worksOffline` is the opt-out for the buttons that are the
*answer* to being offline. Local controls — the language toggle, view switches,
dismissals — are untouched, because they never needed the server.

**Cached lists stay readable and are marked stale once, at the top.** Doc 05 §5
asks for a per-list marker; one line in the banner covers every screen at once,
and five little grey notes on a phone say less than one. Recorded as a
deliberate deviation rather than an omission.

Three things came out of building it:

| Found | What it was |
|---|---|
| **The 30-second rule quietly meant 47** | Doc 05 §5 offers a manual retry once it has been failing for 30 seconds. Deriving that from the probe ladder — 2 + 5 + 10 + 30 — put the fourth failure at about 47 seconds. It runs its own timer now, and a test says so. |
| **A clock read during render** | `Date.now()` inside the component decided whether to poll at ten seconds or thirty, so two renders of the same state could disagree. React's own lint rule refuses it. The decision moved into the store, where it happens once, in an event. |
| **A counter kept in two places** | The probe count was component state *and* store state, which meant resetting it inside an effect on recovery — a cascading render, and the same lint rule again. The store's copy is the only one; coming back online replaces the whole state, so it resets itself. |

**Driven in both applications with the network genuinely cut** — `fetch` replaced
with a rejection, which is what a phone leaving Wi-Fi looks like to the client.
The banner appears, the orders list stays readable, the sign-in button greys out
while the language toggle does not, the retry button appears after 30 seconds and
not before, and restoring the network clears all of it. Sixteen tests.

**Worth knowing for the next session:** the in-app browser pane runs hidden, and
React Query suspends interval refetching on a hidden document — so **polling
does not happen there at all**. Eight seconds of a supposedly-dead network
produced zero requests and no banner, which looks exactly like the feature not
working. Trigger a request explicitly (type in a search box, press something) to
observe anything poll-driven.

### An assigned order was still everybody's — 24 August 2026

Reported by the user from the floor, with screenshots, and it was two defects
wearing one coat.

**An assigned order was still listed for everyone.** Assignment refused the
*claim* and nothing else: the card appeared in every picker's list with its
position badged *თავისუფალი*, work they could see, could not take, and had no
way to understand was already somebody's job. The manager's decision was
invisible to exactly the people it was about.

**And reassigning mid-pick took nothing back.** A colleague holding a position
went on holding it while the order moved to somebody else — two people owning
one item, with the app agreeing with both. BR-74 always allowed reassignment
mid-pick; nobody had written down what happens to the person mid-pick.

**The rule that resolves both: assignment reserves what the assignee can
actually pick, and nothing else.** Their reach is their own team plus `ორივე`.
Within it, the order leaves every other picker's list entirely. Outside it,
nothing changes — and that half is what keeps a warehouse moving, because
locking a mixed order's parts lines to an oils picker would leave them
unpickable by anybody, and BR-48 makes completion depend on every department.
Chosen with the user, along with keeping assigned orders visible in the
read-only all-items view (BR-55), where nothing is claimable anyway.

Reassignment now releases a held position inside the new assignee's reach and
tells its holder, who may be standing at a shelf with the goods in their hands.
**Nothing is voided** — as with a force-release (BR-06) the units are off the
shelf and staying with the order, and the count carries to whoever picks it up.
Unassigning releases nobody: reopening an order to everybody is no reason to
interrupt the person already picking it. `release_count` does not move either,
for the same reason a force-release does not touch it — this is the item being
taken away, not abandoned.

**A third defect fell out of the user's own test data.** Their order held one
**oils** line and had been assigned to a **parts** picker. BR-12 means the
assignee could not pick a line of it, so the assignment reserved nothing at all
— and every screen showed the order as theirs. The manager believed the work was
allocated; the assignee never saw it; the item sat there. Refused now
(`ASSIGNEE_CANNOT_PICK_IT`), and the manager's assign control no longer offers a
name the server will turn down. Refused rather than warned: a warning that can
be clicked past is how the order stays unallocated.

Worth knowing about the fix's shape: the rule is written **three times** — a
`Position` queryset, an `Order` queryset, and one object in hand — because the
list, the order screen and the claim each ask it differently. All three use
**positive** lookups deliberately. Negating a condition across a multi-valued
relation makes Django build an exclusion subquery, which inside
`Count(filter=…)` counts something other than what it reads as.

| Found while fixing it | What it was |
|---|---|
| **The manager list's query-count guard fired** | Correctly: the departments lookup adds one query per page. But its baseline was measured on an **empty** list, where that lookup and the group-numbers one both return early and issue nothing — so the first order added looked like a regression. The baseline is one order now, which is the comparison "does not scale with orders" actually means. |
| **A raw identifier was about to reach a Georgian manager, again** | The refusal's first wording interpolated the team into the sentence — and the value is `oils` / `parts`. It names the person instead, and `details.team` carries the value for any screen that wants to render it properly. |

Eleven tests, named for BR-13 and BR-74, including the two halves that pull
against each other: a parts picker **can** claim their own line on an order
assigned to an oils picker, and **cannot** claim a `ორივე` line on it. Driven
against the running backend afterwards on the user's own orders — 81401 and
81500 — including the mid-pick reassignment, and their state restored.

### the client's colours, and the app's name — 23 August 2026

Asked for by the user, who supplied the logo: **bright grey, black, white and
red**, and the name shortened to **WMS**. The extra three letters
were ours; the warehouse calls the system by the company's name.

`shared/src/ui/theme.css` now holds the palette for both applications, imported
by each `globals.css`, so the two cannot drift apart. Three decisions in it are
worth keeping:

**Black is the primary action, not red.** This is the one that matters. The logo
is overwhelmingly black and red appears on it only as accent stripes — but the
real constraint is BR-84: a full-screen **red** flash is how the scanner says
*wrong product*, and doc 05 §2.2 calls that the app's primary feedback channel.
A red *Start* button on the screen immediately before it would put the
warehouse's stop colour on its go control. So red keeps the meaning it had —
rejection, write-off, danger — and is borrowed for brand accent only where
nothing can be mistaken for a warning: the focus ring, the active navigation
marker, links, and the wordmark's own stripes.

**The grey was renamed, not redefined.** Every screen used Tailwind's `slate`,
which is a blue-tinted grey; they use `neutral` now, which is the untinted one.
329 class references, changed rather than aliased, because a colour named
`slate` that is not slate is the same trap as a `sky` that renders red.

**The red was redefined, not renamed.** Tailwind's stock red is a cooler brick,
so the ramp in `theme.css` is the client's instead. Every existing `red-*` class
therefore comes out in the company's red without one of them being touched, and
red still means red.

The name is a shared `Wordmark` component — the letters as real text with the
logo's two red stripes beside them, sized in `em` so it inherits whatever
heading it is dropped into. **The actual logo file is not in the repository**; if
The client supplies the artwork it belongs here, and this is the one place to change.

**Contrast was measured on every screen in both applications**, in the browser,
converting each computed colour and comparing against doc 05 §6's 4.5:1 (3:1 for
large text). Three things came out of it:

| Found | What it was |
|---|---|
| **The picker's bottom bar never marked the current tab** | `next.config.ts` sets `trailingSlash: true`, so the static export serves `/stock/` while the navigation entries say `/stock` — and `pathname === item.href` was therefore never true. No highlight, and no `aria-current` for a screen reader to announce. It had been invisible because the active colour was a quiet blue; a red one made its absence obvious immediately. |
| **Muted text was below the floor, and had been all along** | `slate-400` on white is 2.9:1 where doc 05 §6 asks for 4.5. It carried real text — a picker's "free" status on the dashboard, a deactivated person, a cancelled order. Raised a step wherever it renders text, and left alone on disabled controls, which are exempt and lighten deliberately. |
| **One genuine regression** | Secondary text on a grey panel: the new neutral grey managed 4.35:1 where the blue-tinted one scraped past at 4.75. Fixed in the palette rather than per screen, by taking `neutral-500` two per cent darker — 4.73:1 on a grey panel, 5.1:1 on white. |

**Driven in both applications afterwards**: the picker's six screens and both
sign-ins at 375 px, and all nine manager screens plus the label sheet at desktop
width. No contrast failure remains on any of them.

Driving the manager's side needed a manager, and `lasha` is the only active one
— signing in as them would have thrown the user out of their own session within
three seconds (BR-54). `qa-manager` was reopened for it and **closed again
afterwards**, which is what §12 keeps it for.

### The stock library — 23 August 2026

Doc 05 §2.10, and the last screen in the picker app. Search by name or article,
a card per product, **total / reserved / available**, no prices.

**It is the only screen in either application that depends on 1C.** BR-82 is
what makes that acceptable: the warehouse keeps no stock ledger at all, so
there is no copy to drift out of step, no bulk sync to watch and no
reconciliation job to write — and the whole cost of that lands here, on one
screen, in one moment. Everything a picker actually does — claiming, scanning,
completing, returns, clocking out — is untouched when 1C is down. **The screen
now says so**, in a line under the failure, because "1C is unavailable" on a
phone otherwise reads as *the app is down* and the picker goes to find a
manager.

**Searching is submitted, not typed, and that is a deliberate break with every
other list in the app.** The others debounce 300 ms and re-query as somebody
types, which is right when the search is a local `icontains` scan over a few
thousand rows. Here each search is an HTTP call into another company's system
with a three-second timeout and no retry (doc 04 §7.5), and a picker typing
one-handed with a four-litre bottle in the other hand pauses often enough that a
debounce fires two or three times for one word. The phone's keyboard offers
**search** rather than a newline, so nothing has to be reached for.

**The card shows the arithmetic rather than three bare numbers.** Total, then
reserved as a negative, then available under a rule — BR-22 written out. Three
figures side by side invite "reserved by whom, and does that come off the top?"
every time somebody reads them, and the answer is worth two lines of layout.
Rows rather than columns for a second reason as well: `ხელმისაწვდომი` is
thirteen Georgian characters and does not fit a third of a phone.

**Two things were found by building it:**

| Found | What it was |
|---|---|
| **A 503 from 1C was retried four times before anybody was told** | The app-wide policy retries anything `isRetryable` says yes to, and `ONEC_UNAVAILABLE` says yes — correctly, since pressing the button again is exactly what a picker should do. But it is a **definite answer**, not an unreachable server: the backend already waited three seconds for 1C and does not retry it either. Four backed-off attempts on top of that is **forty-five seconds of blank screen** before the picker learns something the app knew after one second, and five calls into a system already in trouble. This screen retries only what nothing answered at all. |
| **`pnpm typecheck` had never been run** | It fails on `master`, in `tailwind-source.test.ts`, over an indexed match under `noUncheckedIndexedAccess` — from the **initial commit**. The handover's verification list has `pnpm types:check`, which checks that the *generated* types are fresh, and the similar name hid the gap. Both are in §12 now. |

**The department field was a loose `CharField` and is a `ChoiceField` now**, per
§4.5's rule about tightening an enum when a screen touches it. It generated as
`string`, so the screen's Georgian department labels would have compiled with a
case missing — which is exactly how `blocked_not_found` once reached a Georgian
manager.

**Two tests were added to the backend**, both named for BR-82. One asserts the
library answers `503` when 1C cannot be reached — `RealOneCClient` raising it
was already covered, but nothing checked that it arrived at the picker as
something they can act on rather than as a 500. The other asserts the claim this
screen makes on the picker's behalf: with 1C refusing every call, the order list
still answers and a position still claims.

**Driven against the running backend**, at 375 px: a search by name, a search by
article, a search matching nothing, the 1C-down state and its retry, and both
languages. The response was checked on the wire for BR-33 — a picker's rows
carry no `unitPrice` field at all. Measured rather than eyeballed, as doc 05
§2.2 asks: the search box and its button are both 72 px, the item name is 20 px,
every nav target is 72 px, nothing scrolls sideways and no Georgian label clips.

### A good return goes back on a shelf too — 23 August 2026

Raised by the user. BR-26 recorded the return and told 1C, and left the bottle
sitting on the counter with nothing tracking it. It now raises a
return-to-shelf task like any other, closeable by anybody (BR-49).

**And 1C is told when it is shelved, not when it is taken.** Decided with the
user against the alternative, which was what the code did before: telling 1C at
the counter makes the unit orderable while it is still standing there, and the
picker sent to fetch it finds an empty shelf. The event is keyed on the task, so
completing one twice cannot credit the stock twice (BR-64).

A task from 1C reducing an order tells 1C **nothing** on completion — those
units never left 1C's ledger, so there is nothing to give back. Only a
customer's return adds stock.

Two things fell out of it, both caught by guards rather than by reading:

- **`ReturnToShelfTask.order` had to become nullable.** A customer return
  arrives at the counter with no order behind it, unlike the other three
  reasons, which are all 1C changing an order it had already sent us. The
  serialiser was reading `task.order.doc_number` unconditionally, which would
  have taken down the **whole list** rather than one row.
- **The union guard did its job twice over.** Adding `good_return` to the reason
  enum broke the frontend build, because the picker's screen had no label for
  it — and looking at why turned up the null above.

### The profile screen, and two labels that had gone wrong — 23 August 2026

Doc 05 §2.11, plus the monthly history the user asked for. **BR-04's refusal is
the part worth building carefully**: clocking out while holding a position is
refused, and doc 05 §2.11 asks for that to be a link to the position rather than
a dead end. A picker at the end of a shift told "no" with nothing to press is
how a phone gets left clocked in overnight, and BR-51's counts are measured
against shifts. The warning is also shown *before* the button is pressed.

The manager reads the same months from a dialog on the people screen —
`ActivityDialog`. Doc 05 §3.7 describes a fuller picker detail view that does
not exist yet; this answers the question that was asked without pretending to be
that screen.

Two labels were wrong, both found by looking at the finished screen:

- **`Intl.DateTimeFormat("ka-GE")` rendered "August 2026" to a Georgian
  picker.** The locale data is not always present, and it fails by silently
  falling back to English rather than by erroring. Month names are written out
  in `ka.json` now — which is also what `shared/src/lib/time.ts` had already
  decided for dates, for the related reason that `Intl`'s output changes between
  ICU versions.
- **`common.week` still said "7 დღე" / "7 days"** after the window became a
  calendar week. The counter was right and the label was describing the old
  behaviour, which is worse than either being wrong on its own. It reads
  "კვირა" / "Week" now, with "from Monday" underneath it on the profile.

### Activity by calendar month — 23 August 2026

Raised by the user, in two halves.

**The week was wrong.** BR-51's three counters: "today" was already the Tbilisi
calendar day and "month" was already from the 1st, but "week" was the **last
seven days, rolling**. So a Monday morning still counted most of the previous
week's work and the number quietly shrank as the week went on — two pickers
comparing figures, or one comparing themselves to last week, were comparing
windows that line up with nothing anybody says out loud. It runs from **Monday**
now, on the user's instruction, computed on the Tbilisi business date so an
order finished at 01:00 on Monday belongs to the week that has just started.

**And a history nobody could see before.** `GET /me/activity` gives a picker
their own months; `GET /manager/pickers/:id/activity` gives a manager somebody
else's. Deliberately the same figures from one service function: a manager and a
picker looking at the same month must see the same number, or the conversation
about it starts with an argument about the number.

Three decisions worth keeping:

- **Its own endpoint, not part of `/me`.** `/me` is polled every three seconds
  by every phone in the building, and this is a year of history that changes at
  most once a day.
- **Months with no work are included as zero.** A gap in the list reads as data
  missing rather than as a month somebody was on holiday.
- **Grouped in Python, not by the database.** SQLite's date functions cannot
  express the Tbilisi business day (BR-50), and a month boundary wrong by four
  hours files every late evening under the wrong month.

**Readable off shift**, unlike everything else a picker can reach. BR-70 gates
warehouse *work* — reading the order list, claiming, scanning — and looking at
your own history is not work. The permissions matrix caught the exemption and
now records why.

### Return to shelf — 23 August 2026

Doc 05 §2.9, and the whole screen is shaped by two absences: **no team filter**
(BR-49, because a bottle in the wrong place is a problem for whoever walks past
it) and **no scan** (BR-19, because the units were counted when they were
picked and this is a physical chore rather than a stock movement).

**Where these tasks come from was worth confirming rather than assuming.** They
are raised when **1C changes an order after the work was done** — doc 01 line
503, "line deleted, or quantity reduced, work already picked". Reporting a
shortage does *not* raise one: BR-75 tells the picker to re-shelve there and
then, while they are holding the units, which is a different situation from
units left loose by somebody else's decision. Tested by having 1C cut a
fully-picked order from three to one, which produced a task for the surplus two.

**A raw identifier was rendering to the picker.** The row showed `qty_reduced`.
`ReturnTask.reason` was a loose `CharField`, so it arrived in TypeScript as
`string` and the screen printed whatever it was handed — the same shape of
defect as `blocked_not_found` reaching a Georgian manager (doc 06 §4.5). It is a
`ChoiceField` now, the union makes a missing case a build failure, and the
Georgian is taken verbatim from the backend's own `ReturnReason` enum.

Tightening it also renamed a *different* generated type: `ReasonEnum` became
`RejectionReasonEnum` once a second `reason` field with choices existed, and the
frontend build broke on it immediately. That is the contract guard working
exactly as doc 02 §3.4 intends — a rename surfaced as a compile error rather
than as the wrong enum being silently read.

### The returns screen — 23 August 2026

Doc 05 §2.8. **The first question is which kind of return this is**, asked
before the scan rather than after, because BR-30 makes the two genuinely
different: a customer return is stock that already left the warehouse's count,
so a later write-off tells 1C nothing — while damage found on a shelf was
counted as sellable, so writing *that* off **reduces 1C's stock**. Same form,
same photo, opposite consequence. The shelf-found button carries the warning on
its face rather than a screen later, and inferring which one a picker meant is
not a decision software should be making.

BR-29's photo and reason are both mandatory, enforced twice over: the button
will not enable without them, and the server refuses regardless —
`PHOTO_REQUIRED` and `REASON_REQUIRED`, both confirmed against the running
backend. The photo input uses `capture="environment"`, which opens the phone's
own camera rather than a file browser, and falls back to a file picker on a
desktop so the form is testable at a desk.

A good return defaults its quantity to the **pack size that was scanned**
(BR-58): quantities are always units, so a twelve-pack's barcode coming back
means twelve units, and starting at 1 would make the common case wrong and rely
on the picker noticing.

**Verified against the running backend**: identify, an unknown code refused with
`UNKNOWN_BARCODE`, a good return, a flawed customer return, a shelf-found item,
and both mandatory-field refusals — with a real JPEG built in the browser, so
the multipart shape the client sends is the shape the server accepts.

**Not verified in a browser**: the screen's own product card and its two forms,
which sit behind a camera scan that the development browser blocks. The user's
camera works and they can reach them.

### Releasing a claim is counted, not capped — 23 August 2026

The user asked whether a picker who takes a position and puts it back should be
rate-limited, so it cannot be spammed. The answer arrived at, after looking at
what release actually does: **no cap, and count it instead.**

A cap earns nothing and can strand somebody:

- **Releasing gains a picker nothing.** BR-51 counts positions *finished* — a
  scan that brings the item to its full quantity. Claiming and dropping does not
  move that number.
- **They can only hold one at a time** (BR-02), so the most that can be blocked
  at any moment is a single item.
- **BR-04 refuses clock-out while a position is held.** Releasing is the only
  way out. A picker who had hit a daily limit could neither finish, nor release,
  nor go home — a support call caused by a rule protecting against something
  that costs nothing.

**And a cap does not catch what is actually worth catching.** The behaviour
worth seeing is avoidance — dropping the 200-litre drum and taking something
easy. The item name and quantity are on the row *before* anyone claims it, so a
picker dodging work simply never claims it and never approaches a limit. The
only people a cap would catch are the honest ones fixing a mistap.

So `Position.release_count` is incremented on a picker's own release (**not** on
a manager's force-release, which is somebody taking a position away rather than
a picker abandoning it) and surfaced two ways:

| Where | What it says |
|---|---|
| The manager's dashboard, "needs attention" | `positionsRepeatedlyDropped` — still-open positions dropped three or more times. One release is a wrong tap on a phone held one-handed, two is coincidence, three is the warehouse saying something. Like `manuallyCompletedToday`, a number that should stay at zero rather than a queue to empty. |
| The manager's expanded order rows | A badge from two drops upward, naming the count. |

**The picker's own app deliberately does not draw it.** Somebody who sees that
four colleagues have already abandoned an item learns that it is not their
problem, which is precisely the behaviour the number exists to find.

The count is about the **item**, not the person: one that everybody drops is
usually mislabelled, out of reach, or not where the system thinks it is. That is
a warehouse problem with a fix. It also goes back to zero once the position is
picked, because by then the warehouse has answered the question.

**BR-06 is unchanged** — "only the picker or a manager force-release unlocks
one" still holds exactly as written. Nothing was added to doc 01.

### And the thing that mattered more: releasing after scanning

Raised while answering the above, and it is the case that could genuinely lose
stock. Unlike a shortage or a not-found report — which void the scans and tell
the picker how many units to put back (BR-75) — **releasing voids nothing**. The
count stays, so the next picker continues from 4 / 18.

That is right, because the units are physically off the shelf and staying with
the order. But it is only right if the picker knows to leave them there.
Releasing said nothing at all, so the next person would go looking for fourteen
bottles while four sat on somebody's trolley.

The app now asks before releasing, and the question is not "are you sure":
*"4 units are already collected. Leave them with the order — the scans are not
cancelled."* Chosen by the user over cancelling the scans (safe, but throws away
real work) and over refusing to release once scanning has started (unambiguous,
but strands anyone called away).

### Found by the user driving the picker's orders — 23 August 2026

Three in one message, and two of them were the app disagreeing with doc 01
rather than with a preference.

| Bug | What was wrong |
|---|---|
| **The order screen showed another department's items** | BR-47 says a picker sees *their team's* positions, with a count of the rest. The order **list** filtered by team from the first commit; the order **detail** listed every row. So an oils picker opened an order and found parts items in it — visible, unclaimable, and nothing they had asked to see. Now the default view lists only their own departments (theirs plus `both`, BR-12) and reports the rest as a count, with a line saying the order is not finished until both departments are (BR-48). |
| **The all-items counter described a slice the picker had navigated away from** | BR-48 says the progress counter shows the picker's own share, which is right in the default view. In the all-items view it is not: an order holding one oils position and two parts ones read **"0 / 1"** in both views. The counter now follows the view — `0 / 1` with "+2 other" in the default one, `0 / 3` in all-items, where "+2 other" is dropped because it would count the same items twice. `positionsTotal` and `positionsCompleted` were added to the card for it. |
| **A live Start button on work the rules would refuse** | BR-02 allows one held position, and `claim_position` had always enforced it — so the rule was never breakable. But the server still marked every other vacant position `claimable: true` while a picker was mid-pick, so the app drew a working Start button that answered with an error. That reads as a broken app rather than as the rule the lock banner is on screen explaining at that very moment. `claimable` now accounts for it, at the cost of one constant query per order detail. |

**The all-items toggle looked broken and was not.** Every seeded order contains
an oils item, so for an oils picker the two views listed the same orders. Worth
knowing before concluding the toggle does nothing: it needs an order belonging
wholly to one department to show any difference at all.

### Found by driving the picker's way in — 23 August 2026

| Bug | What was wrong |
|---|---|
| **The document lied about which language it was in** | Both layouts hard-code `lang="ka"`, which is right at build time, and `setLanguage` updated the attribute when somebody pressed the toggle. **Nothing updated it on a page load.** So anybody who had chosen English got an English interface inside a document still declaring itself Georgian, on every visit after the one where they switched — a screen reader announcing English words with Georgian pronunciation, and nothing visible on screen to suggest anything was wrong. **The manager app had it too**; the fix is in the shared `LanguageProvider`, which both apps already mount, and is guarded by a test. |
| **The bottom navigation announced itself as "Orders"** | `aria-label={t("nav.orders")}` on the `<nav>` landmark — the label of its first link standing in for the whole bar. |
| **A primary action could sit below the fold on a phone** | `min-h-screen` is `100vh`, which on mobile includes the strip behind the collapsing browser toolbar. Doc 05 §2.2 puts every primary action in the bottom third precisely so a thumb reaches it; `100vh` puts it just past the bottom edge until the page is scrolled. `min-h-dvh` throughout the picker app. |

**And one test that was not testing anything**, found by sabotage rather than by
reading it. The check that the manager app never sends a picker's token passed
with the guard removed, because an app that never opts in also never *reads*
storage — so it proved the module is not eager and nothing about the opt-in
check itself. The test that catches it hands the token over directly, which is
how it would really happen: `loginOnDevice` stores a token as part of signing
in, and somebody wires the manager's sign-in to that function by mistake.

### Found by the user driving it — 23 August 2026

Nine more, and the pattern from module 11 held: a test suite of six hundred
found none of them.

| Bug | What was wrong |
|---|---|
| **Every dialog closed while selecting text** | Selecting a number by dragging and releasing past the edge of the field closed the dialog and lost the work. A click's target is the nearest common ancestor of press and release, so a drag out of a text field produces a click targeting the dialog itself — indistinguishable from a backdrop click. Both ends now have to be on the backdrop. In the shared `Modal`, so it affected write-off, deactivation, manual completion and the import commit too. |
| **The barcode dialog vanished mid-task** | Giving a product its first barcode on the "no barcode" tab took the row out of the list, and the dialog was rendered from a lookup in that list. It went with it, while somebody was still reading what they had just done. |
| **The dialog named the wrong barcode** | The list is ordered by pack size, so the code just added is not the last entry — and the confirmation took the last entry. A manager who typed one number and was shown another reasonably concluded the system had changed it. The server now says explicitly what it added. |
| **"Issue a warehouse code" appeared to do nothing** | It ignores the barcode field by design, so pressing it with a number typed sent a request, got back the code that already existed, and changed nothing on screen. Reads as a broken button rather than the wrong one. Now disabled while the field has content, with the reason underneath. |
| **A searched work queue lied** | Searching inside the no-barcode tab said "every product has a barcode" while the tab badge beside it said three. A filtered list can only report that the filter matched nothing. |
| **The count and the list disagreed** | The dashboard's no-barcode count excluded discontinued products; the list did not. |
| **The spreadsheet export was unreadable** | openpyxl's default column width is eight characters, so every Georgian heading was clipped — `დასრულებული შეკვეთები` rendered as `დასრულ` — and money was written as text, so selecting a column totalled zero. It reads as the report being wrong rather than the file being badly built. |
| **Printing printed the application** | The sidebar, the signed-in header and the date controls, with the 1280 px minimum width intact so the last column of every table fell off the page. |
| **The report's "PDF unavailable" notice outlived its range** | It stayed on screen after changing months, reading as a fresh failure for a range nobody had tried to export. |

### Performance

Four N+1 patterns on endpoints polled every 3 seconds, all now **constant**
regardless of data volume, guarded by `tests/test_query_counts.py`:
`/manager/pickers` 36→6, `/manager/dashboard` 20→14, `/orders/{id}` 11→6,
`/orders` 7→5. The same guard was applied to every field added in module 11 —
the dashboard's three attention counts, the order list's progress, and the issue
queue's 1C delivery lookup.

---

## 6. What the backend had to grow for the screens

Doc 04 and doc 05 disagree in three places, and each only surfaced when the
screen was being written. Every screen is built now, so this list is closed —
but it is the pattern to expect from the offline banner and the native build
too: what the documents leave out shows up when something is drawn.

| Missing | Why it mattered |
|---|---|
| **`claimedAt` on a held position** | Doc 05 §3.3 highlights a position held over fifteen minutes. Without a claim time the rule cannot be implemented at all. Added to the dashboard's `holding` only — the picker's lock banner has no use for it. |
| **A dashboard `attention` block** | Flawed awaiting write-off (BR-56), articles with no barcode (R-10, BR-61), articles unreviewed (BR-36). Doc 04 §5.1 never listed them; doc 05 §3.3 asks for all three. |
| **`GET /manager/orders/:id`** | Doc 04 §5.2 lists force-release but nothing that hands a manager a position id. The picker's `/orders/:id` is guarded by `IsClockedIn` and can never answer a manager. |
| **`positionsTotal` / `positionsCompleted`** | Doc 05 §3.4's progress column. The manager's covers the **whole** order, unlike the picker's card which counts only their team's share. |
| **`groupOrderNumbers` on a manager order row** | BR-11. `groupKey` alone cannot tell a grouped order from a lone one — every distributor order has a key. |
| **`sentToOneCAt` on a discrepancy** | Doc 05 §3.5 requires "Queued" to be distinguishable from "Sent to 1C". 1C **polls us**, so forwarding and 1C knowing are different moments. |
| **Per-queue open counts** | Doc 05 §3.2's sidebar badges. One combined number does not say which page to open. |
| **`department` on a stock row was a loose `CharField`** | The picker's card names the department in Georgian, and a `string` would have let the lookup compile with a case missing (§4.5). A `ChoiceField` now, like the other enums a screen touches. |
| **`mustChangePassword` on `/me`** | The gate is read after a reload, and a state that survives only in memory is a prompt somebody skips by pressing refresh. |

---

## 7. The applications, and the rules that shaped them

**Nothing in this section is outstanding — §7a is the list of what is.** This
records what the two apps are and the constraints anybody changing them has to
keep, because every one of them was paid for by something going wrong.

### The picker application — doc 05 §2

**Every screen in doc 05 §2's map is built and driven**: sign-in, the password
gate, clock-in, the shell and lock banner, orders, one order's positions,
collection with its three tabs, returns, return-to-shelf, the profile, and the
stock library.

The numbers doc 05 §2.2 gives as requirements were measured rather than
eyeballed: the primary action is 72 px on every screen and sits in the bottom
third, every nav target is 72 px, the held item name is 20 px, no screen scrolls
sideways, and no Georgian label clips.

**The offline banner, the stale marker and the polling back-off are built** in
both applications — doc 05 §5, see §5 for what building them turned up.

**The PWA manifest and service worker are built** (doc 05 §2.1 — installable,
portrait locked). Whether a phone actually offers to install it is unverified
and cannot be verified from a desktop: it goes with the aisle test below, on the
same phone.

Doc 05 §3.7's picker detail view is built — see §5 for what it deliberately
does **not** show, and why.

`min-h-dvh`, never `min-h-screen`, on any full-height picker screen. `100vh` on
a phone includes the strip behind the collapsing browser toolbar, so a primary
action pinned to the bottom sits just below the fold until somebody scrolls —
which is the one thing doc 05 §2.2's bottom-third rule exists to prevent.

**The constraints in doc 05 §2.2 are functional, not cosmetic.** The picker
holds a phone in one hand and a four-litre bottle in the other:

- Touch targets ≥ 56 px; the primary action on any screen ≥ 72 px. `Button`
  already carries these as `md` and `lg`. **`sm` is manager-only — never use it
  in the picker app.**
- Every primary action in the bottom third of the screen.
- Scan feedback is a full-screen green or red flash, ≥ 400 ms, **no sound**
  (BR-84), with an icon and text so it never depends on colour alone.
- **No manual quantity input exists anywhere** (BR-03). There is no number field
  to disable — it does not exist.
- The persistent lock banner (doc 05 §2.4) is the most important component: it
  explains *why* everything else is disabled. Without it BR-02 reads as a broken
  app.
- `me.heldPosition` is the **only** record of what a picker holds. Never mirror
  it in local state — a copy eventually disagrees with a manager's force-release.

**BR-72 and BR-84 are both built and BR-72 is tested** — see §5 for what a real
bottle changed about its numbers, and read `ScanViewfinder.tsx` before touching
the camera.

**The scanner is configured for every symbology, and that was not optional.**
BR-69's warehouse codes are `WMS-<article>-<pack>` — letters and hyphens, which
EAN-13 cannot encode at all. A scanner set up for the retail catalogue alone
will silently never read one, and the failure looks like a broken label rather
than a missing configuration line. Enable **QR** and **Code128** alongside the
retail symbologies in whichever `ScannerProvider` is in use (doc 02 §9.2), and
print the warehouse labels as **QR**: it is a 2D symbol, so it reads at an
angle, in poor light and with part of the label scuffed, where Code128 needs a
sharp level shot — which is the one thing an aisle reliably does not offer.

Worth folding into the week-2 field test: scan a printed `WMS-` label at the
same time as the EAN-13 on a curved bottle.

The `ScannerProvider` interface must exist from the first commit (doc 02 §3.5)
so the scanner can be swapped for Capacitor + ML Kit without touching UI or
state.

## 7a. The plan, in order — agreed 24 August 2026, amended 25 August

**This is the section to act on.** Everything above describes what exists; this
is what does not. The order matters: steps 10 to 12 cannot happen before there
is a server, and steps 1 to 3 do not depend on anything at all.

### Step 0 — brand and article, and it goes first

**0. Make a product a brand and an article — done.** §3 records the decision
and the three things building it changed. 761 backend tests, 98% coverage,
green in random and reverse order; `test_product_identity.py` is where the rules
are proved, and `test_br90_a_box_of_the_wrong_brand_is_refused` is the one to
read. Both applications compile and their 174 tests pass.

**Driven on the running system**, per §11: the catalogue's **საერთო არტიკული**
tab lists JAPKO 1234 and FEBI 1234 side by side with the brand leading, search
by brand finds one of them, the stock library gives them separate figures, and
an order carrying both loads as two positions reading `JAPKO · 1234` and
`FEBI · 1234`. **That order used to be refused outright as a duplicate
article.**

The fake 1C now carries that pair, so anybody running the stand-in meets the
case rather than a catalogue where every article happens to be unique.

**It is step 0 rather than step 9 because two things ahead of it depend on it.**
The 1C brief (step 1) now carries the stock call shaped per brand and article,
and the barcode spreadsheet (step 2) grows a brand column — and step 2 is a
walk-through of the whole warehouse by hand. **Retrofitting a column into a few
thousand walked rows is the expensive version of this**, and it is the only
part of the plan that cannot be redone cheaply.

The shape, for reference:

1. **`Article`** gains `brand` and a derived primary key `brand~article`. Doc 03
   §5 has the model, the two constraints, and why it is a derived column rather
   than a `CompositePrimaryKey` — a foreign key cannot point at one, and five
   models point here.
2. **Resolution on intake** (`BR-91`) lives in
   `catalog/services.py::resolve_product`: a stated brand decides; otherwise the
   article decides where it carries one product, and where it carries several
   the line is recorded under no brand and `BR-61` stops it.
3. **No manager route** — `BR-61` and `BR-89` already do it. See §3.
4. **The spreadsheet** — brand column mandatory, `BRAND_MISSING` rejection.
   `RejectionReason` generates into TypeScript, and this is the third time §4.5
   has earned its keep: adding the reason failed the manager build until it had
   a Georgian sentence.
5. **Internal labels** become `WMS-<brand>-<article>-<pack>` (`BR-69`). Codes
   already issued are left exactly as they are — they may be on a shelf.
6. **`BR-89` narrows** to renumbering, and the chain stays. **`BR-92` needs no
   code at all**, which is the point of the key: two 1C registrations of one
   product have the same brand and article and collapse on their own.
7. **Screens** — brand on every product row, the shared-article list on the
   catalogue, and the blocked-line count in the dashboard's attention block.
   **Done**, including the four endpoints that were still sending the composite
   key where a part number belongs (`92c2aaf`, `c78d0c3`).

**There was no data migration**, which is the whole reason this cost days
rather than weeks. `catalog.0006` refuses a populated catalogue outright rather
than ship value-rewriting that could never run against real data, and says in
its own docstring what to do instead. Migrations come in three parts —
release, move, restore — because **SQLite records a foreign key against the
column it was created with**, so four tables have to let go of the key before it
can move and take it back afterwards. An `AlterField` back to an identical field
does nothing: Django compares the two, finds no change, and skips it.

**The test that matters most** is `test_br90_a_box_of_the_wrong_brand_is_refused`
— a picker holding JAPKO against a FEBI line, same part number on both boxes.
§4.2's sabotage run should be pointed at `BR-90` and `BR-91` specifically: a
resolution that silently picks the first product on a shared article is the
mutation most likely to survive a careless suite.

### Now, and in parallel — nothing here waits on anything else

**1. Send the 1C brief to the client's developers.** `Docs/07-1c-integration-brief.md`
with `Docs/api-contract.yml`. **The longest lead time in the project**, and it
runs on somebody else's calendar. Written and ready to send.

Four answers are needed back now, and one changes what a number means: **does
1C's stock figure already exclude 1C's own reservations?** If it does, the stock
library subtracts twice and the available quantity a manager reads is wrong. One
line either way — but nobody can guess which.

**The fourth is new (`Q-7`): does 1C hold the brand as a real field?** Nothing
waits on the answer — the brand is read from the name and that works — but a yes
replaces a parse with an exact value. §7a of the brief also tells them the one
thing they must fix themselves: a product registered twice splits **their** stock
figure, and only they can sum across it.

**2. ~~The barcode walk-through~~ — retired 2 October 2026.** 1C holds the
barcodes (§3, *Events go to 1C*). What is left is a spot check before launch:
scan a sample of real boxes, single and case, against what 1C returns. Still ask
The client **how many articles are carried by more than one brand** — the true size of
`R-13`, and the only lines that can ever stop and ask a manager.

**2a. Confirm the two barcode calls with the client's 1C developers** — doc 07 §5.5 and
§5.6 are our proposal. If their shape differs, the change is confined to
`RealOneCClient.get_barcodes` and `lookup_barcode`.

**3. Get the server details.** A VM, the domain, the client's public IP.
`grep -rn TODO Backend/deploy/` is the whole list of blanks; there are four.

### Code that is agreed and unstarted — roughly two weeks

**4. Push delivery** (~2 days, blocked on Firebase credentials). Everything
except the sending exists: `PushSubscription`, `POST /api/push/subscribe`, the
fan-out to clocked-in pickers (BR-35, BR-53) and to managers (BR-76), and a
`Notification` row for every event. `_push()` logs and returns —
`firebase-admin` is not installed. **Both apps**, on the user's instruction:
pickers on the phone and managers at the desk.

**5. The native app** (~3–5 days plus Google's review). §8 has the detail and
the token decision is already made and built. What remains is Capacitor, an
Android project, icons and a splash, a signing key, a Play developer account,
`API_BASE_URL` pointed at the real host, the Capacitor origin added to CORS, and
`NotModifiedError` finally handled — browser `fetch` never surfaces a 304, but a
native HTTP client does.

**6. Automated browser tests** (~3–4 days). Doc 02 §10 asks for Playwright and
it was never built. The rules have 852 tests; **the screens have none**, and
every screen defect in §5 was found by a person using the thing rather than by a
test. Cover the flows that would cost the most to break: sign in → clock in →
claim → scan to completion; a shortage with its re-shelving instruction; a
return; a write-off; the report reconciling.

**There is somewhere to put them now.** `.github/workflows/ci.yml` runs the
backend suite, both frontend suites, both typecheckers, the contract freshness
check, the lint and both production builds on every push. Adding Playwright is a
job in that file rather than a decision about how any of it runs.

**7. A QA pass** (~2 days). A written test plan walked end to end on the
**deployed** system, in Georgian, on the real phone — every documented state:
loading, empty, error, offline, permission-denied. Not the same as step 6: that
guards against regressions, this is the sweep before handover.

**8. Two loose enums** (~30 minutes). `Order.status` and `Order.priority` are
still `CharField`s. See §4.5 — a bare `CharField` generates as `string` and lets
a screen key its labels off the wrong enum and compile cleanly, which this
codebase has shipped once already.

**9. Apply the Georgian corrections** when the review sheet comes back (~half a
day), then regenerate with `manage.py export_vocabulary`. **Step 0 adds strings**
— the shared-article list, the blocked-line prompt, the two new import
rejections — so it is cheaper if step 0 lands before the sheet goes out.

### Then, once there is a server

**10. Deploy**, run the restore drill on the real machine, and confirm the PDF
export works there — it needs libraries absent on Windows, which is why it fails
locally.

**11. Install it on a phone** from the deployed address and confirm Android
offers it. The one thing about the app that could not be verified from this
machine: the in-app browser refuses service worker registration outright.

**12. The field test that cannot be deferred.** Doc 02 §3.5 is emphatic:
**EAN-13 on curved bottles, under warehouse lighting, on the real phone, in the
real aisle.** Browser scanning is slower than native; if it fails, step 5's ML
Kit scanner is the answer, and the `ScannerProvider` interface is why that swap
touches no screen. Scan a printed `WMS-` label in the same session.

**The camera needs a secure connection.** `getUserMedia` is refused on a plain
`http://192.168.x.x`, and it looks exactly like a broken scanner. Deploy first,
or use a tunnel that terminates TLS. `Backend/deploy/README.md` has the detail.

**Only the user can run this test.**

### Before launch

**13. Review the department mapping** — every new product defaults to `parts`
until a human confirms it (BR-36), and the screen already lists them. **Walk the
shared-article list in the same sitting**: those are the only products where an
order line's brand has to be read, so a manager who has seen them once will
recognise the question when it comes.

**14. Create the real accounts and close the test ones** — `qa-picker`,
`qa-drive`. BR-86: deactivate, never delete.

**15. One pilot week, paper alongside, one team** (D-17). If the app has a bad
morning in week one, eight idle pickers with no fallback is the outcome that
must not happen.

**16. Train, and hand over the runbook.** Doc 01's target is hours, not days.

---

## 7b. What it costs to run

Estimated 24 August 2026 for **8 pickers and 2 managers** — doc 01's warehouse.
Nothing here is licensed; the recurring cost is a small VM and a bucket.

| | Cost | Note |
|---|---|---|
| **Cloud VM** | €5–25 / month | Doc 02 §11 specifies 2 vCPU, 4 GB, 40 GB **local SSD**. Low end from a budget European host, high end from a large provider. Oversized for ten users on purpose. |
| **Off-box backup storage** | €1–5 / month | Nightly gzipped snapshots. The database is measured in megabytes; almost any object store covers years of them. |
| **Domain** | €0–20 / year | The client owns one — a subdomain costs nothing. |
| **HTTPS certificate** | **€0** | Caddy obtains and renews it from Let's Encrypt automatically. |
| **Push notifications (FCM)** | **€0** | Firebase Cloud Messaging has no charge at any volume this warehouse will reach. |
| **Google Play developer account** | **$25 once** | Only for a store listing. Installing from the browser to a home screen costs nothing. |
| **Database licence** | **€0** | SQLite now, PostgreSQL later — both free, and doc 02 §3.2 keeps the move a settings change. |
| **Monitoring, email, SMS** | **€0** | None used. `GET /health`, JSON logs, journald. |

**Realistically €10–30 a month, plus $25 once.**

**Two things would change that, and neither is close:**

- **PostgreSQL**, once concurrent users pass roughly 50 or reporting starts
  competing with picking (doc 02 §3.2). A managed instance is €15–50/month; on
  the same VM it is free.
- **A second machine.** SQLite requires one — doc 02 §11 is explicit that
  pickers on separate machines corrupt the file. Splitting app from database is
  a PostgreSQL decision, not a hosting one.

**Hosting locally in Georgia is a jurisdiction question, not a speed one.**
Tbilisi to a German data centre is roughly 60–80 ms, which is nothing beside a
3-second poll.

---

## 8. Carried forward — raised by the user

### The picker app ships as a downloadable mobile app, not only a web page

**Confirmed by the user on 24 August 2026 and now step 5 of §7a**, along with
push notifications for pickers *and* managers. The manager app stays desktop
web — the user was explicit that signing in on a phone is a later question, not
a current one.

The plan accommodates this and the Next.js decision helps. Doc 05 §2.1 specifies
an installable PWA — it installs to an Android home screen from the browser
today, no store involved. For a store listing the route is **Capacitor**, which
wraps a folder of static web files into a native app. `output: "export"`
produces exactly that folder.

What will need work, and is not free:

| Concern | Why it changes |
|---|---|
| **Session cookies** | ✅ **Settled 23 August 2026 — token auth, built.** See §3 "The picker's phone carries a token". |
| **`API_BASE_URL`** | Inlined at build time. A native build needs it pointed at the real host. |
| **304 handling** | A native HTTP client surfaces `304` verbatim; browser `fetch` never does. `NotModifiedError` exists for this — no caller handles it yet. |
| **CORS** | The Capacitor origin joins `CORS_ALLOWED_ORIGINS`. Already env-driven. |
| **The camera** | The reason to go native at all: ML Kit is faster than the browser's scanner. |
| **Store listing** | A Google Play account, a signing key, a release process. None of it is code. |

The manager app stays desktop web. Nobody assigns orders from a phone.

### Georgian vocabulary

A Georgian speaker must review the warehouse vocabulary before launch (doc 02
§5.7). **The list is built and waiting on a reader** —
`Docs/vocabulary-review.xlsx`, regenerated by `manage.py export_vocabulary`.
See §5 for what it flags on its own. The user has already corrected two labels — prefer the
Georgian already written into the backend's own enums, which a Georgian speaker
wrote: `DiscrepancyType.NOT_FOUND` is `ვერ მოიძებნა`, not the third-person
`ვერ ვპოულობს`. The picker's own first-person `ვერ ვპოულობ` (doc 05 §2.7) is
correct where the picker is speaking about themselves.

### Git — done, and on GitHub since 25 August 2026

Resolved. `Backend/`, `Frontend/` and `Docs/` are all tracked, and the working
practice since is one commit per change with the reasoning in the message. This
entry stays as the record that it was once a real risk: months of work with no
history and no restore point.

**The remote is <https://github.com/Xarataa/wms>.** The default branch is `main` — renamed from `master`, to
match both GitHub's default and what this document had been calling it.

The credential is stored in the Windows credential manager, so `git push` needs
no address and no sign-in. Nothing else is required to save work.

#### `main` is a long way behind the work — read this before cloning

**Everything since the serializer refactor has happened on branches, and none of
it has been merged.** A fresh clone checks out `main` and gets a tree **54
commits behind** what is actually current, missing the whole design-system pass,
the per-barcode BR-72 clocks, the production boot guards and every code-review
fix. Nothing looks wrong; it is simply old.

| Branch | What it is |
|---|---|
| **`refactor/shared-ui-tokens`** | **the live branch — start here** |
| `fix/code-review-findings` | an earlier review pass |
| `backup/before-split` | a safety point, kept deliberately |
| `main` | the serializer refactor, and nothing after it |

Merging to `main` is an open decision, not an oversight. Until it happens,
`git checkout refactor/shared-ui-tokens` is the first command after cloning.

**`fix/code-review-findings` differs from the live branch in ancestry, not in
content**, and it is worth knowing before anybody deletes it wondering what they
lost. One commit was split into three there — one per finding, at the user's
request — where the live branch carries the unsplit original (`1322801`, *A line
1C takes back and asks for again*). Merging the live branch and letting that
branch go is the simple path, and it costs exactly that split: three commit
messages instead of one, on work that is otherwise identical.

**Recovering the split is not worth what it costs**, which is why no command for
it appears here. Sixty-three commits have been made since, by five sessions;
rebasing to recover the archaeology on three would rewrite all of them. The
trade is recorded as accepted rather than pending.

#### Several sessions share this tree, and they share the index with it

Doc 08 §4 carries this for people working on the redesign. It is repeated here
because §8 is where somebody lands when they are reasoning about *git* rather
than about the frontend, and that is exactly the moment it costs them.

**Stage explicit file paths, never a directory.** `git add Frontend/` once swept
another session's in-flight change into a commit; a plain `git add` of the two
translation files would have taken three `auth.*` keys belonging to somebody
else, orphaned from the code that used them.

**Explicit paths are not enough on their own, because the gap between `git add`
and `git commit` is shared too.** A single named file was staged and committed
seconds later, and another session's commit landed in between and carried the
staged change away with it. `d1726c6` contains a paragraph of doc 08 §2 that its
own message says nothing about.

**The tell is a commit that reports `no changes added to commit` when you know
you staged something.** That is not a mistake to correct by staging again — the
work is already in `HEAD` under somebody else's subject line. Look there first.
Nothing is lost when this happens; what goes is the commit message that would
have explained the change, which on this branch is usually the more useful half.

**A red result may not be yours either** — see doc 08 §4 for the typecheck and
test-suite versions of the same lesson.

##### Committing your half of a file two sessions have both edited

The rules above bound what *you* stage. They do not help when your change and
somebody else's are **in the same file** — which happened on 1 September 2026 in
five files at once, `theme.css` and two `AppShell.tsx` among them.

`git commit -- <paths>` is the wrong instinct here, and it is worth knowing why
before reaching for it: it commits the **working-tree** content of those paths,
so it takes the other session's hunks with yours. `git add -p` is interactive
and unavailable to an agent session.

What works is to build the content you mean to commit and put it in the index
directly, **never writing to the working tree at all**:

```bash
# mine-only content, built in a scratch directory from `git show HEAD:<path>`
sha=$(git hash-object -w --path "<path>" /tmp/mine/<file>)
git update-index --cacheinfo 100644,"$sha","<path>"
git diff --cached                 # read it before committing
git commit -F <message-file>      # commits the index, not the tree
```

**The working tree is untouched throughout**, which is the point: the other
session's edits never leave disk, not even for the moment a checkout-and-restore
would cost. Their changes simply remain uncommitted afterwards, exactly as they
were.

Two things to check before committing, because this bypasses the usual safety
of staging what you can see: grep the staged diff for the other session's
markers, and confirm the reconstructed file is still structurally whole —
balanced braces on CSS, balanced comments, valid JSON. Three files were rebuilt
this way that night and the check caught nothing, which is the outcome to expect
and not a reason to skip it.

#### The two half-repositories, and what they are for

The backend and the frontend are **also published as repositories of their own**,
so each half can be handed over, deployed or built without the other:

| | Root is | State |
|---|---|---|
| [`wms backend`](https://github.com/Xarataa/wms) | the Django project | **current** — 54 commits, published from `37a79c2` |
| [`wms frontend`](https://github.com/Xarataa/wms) | the pnpm workspace | stale, and waiting on the redesign to settle |

Each is produced by `git filter-branch --subdirectory-filter Backend` (or
`Frontend`), which keeps every commit that touched that half and rewrites the
paths so the half's own root becomes the repository root. The backend one was
verified before publishing: a standalone clone, `uv sync`, full suite green,
with the three `export_vocabulary` tests skipping for the reason above.

**They become the working homes, not generated output.** An earlier revision of
this section called them mirrors that are republished and never committed into,
and said to refresh them only at a point that meant something. **The user
rejected that and was right**: the end state is submodules, and a submodule is
where the code actually lives — you commit to it directly and the parent records
which commit it points at. There is no mirror to refresh and no republishing
treadmill. The extraction above is a one-time seeding, not a recurring step.

**The intended end state is submodules**, with this repository as the parent
holding `Docs/`, the deployment material and both halves mounted at `Backend/`
and `Frontend/`. That layout puts every relative path back where it is today —
which is the point, because two commands cross the boundary and find each other
by relative path: the frontend's type generation reads Django (§4.5), and
`export_vocabulary` reads the applications' Georgian strings (§7a step 9). Both
now take `WMS_BACKEND` / `WMS_FRONTEND` for a checkout that stands alone, and
both **stop with an explanation naming the path they tried** rather than
quietly doing nothing — a sync that silently found nothing would leave the
committed types describing a server that no longer exists.

**Postponed by decision, not blocked.** The backend half is published and
current, so the remaining step is mounting it — and that is being held until the
in-flight backend work lands, because mounting changes what `Backend/` means
underneath whoever is mid-edit in it. With five or six sessions in this tree at
once, that coordination is the whole of the risk.

**Mount it in place. Do not move the folder.** `git submodule add` refuses a
non-empty directory, and an earlier revision of this section concluded from that
the folder had to be emptied first — and then that a running dev server holding
`Backend/.venv` open made it impossible. **Both conclusions were wrong**, and the
user was the one who said so. `Backend/` can be made a repository where it
stands: `git init` inside it, point it at the remote, register it in
`.gitmodules`, and `git rm -r --cached Backend` in the parent. Nothing moves,
`.venv` is never touched, and the dev server can stay up.

That route also disposes of the danger the old text was right about:
`wms.sqlite3`, `fake_1c.json`, `media/`, `backups/` and both dependency folders
live inside `Backend/` and `Frontend/` **untracked**, and the development
database is the only copy. Deleting and re-cloning destroys it. Mounting in
place never puts it at risk, because `Backend/.gitignore` already excludes every
one of them.

One caveat if the halves ever drift again: mounting fetches the remote, so the
published half must already match the working tree, or checking it out reverts
live files. Publish first, mount second — which is the order this was done in.

**Do not make this repository public without doing one thing first.** §12 lists
the four QA accounts and their passwords, and doc 01 describes how a real
company's warehouse runs. Those passwords are in the *history*, not only the
current files, so deleting the lines would not remove them — anyone could read
them out of an earlier commit. Making it public means rewriting history first,
which is a deliberate operation and not a tidy-up.

**Two uses beyond the restore point**, both worth knowing when §7a step 1 comes
round. the client's 1C developers can be added as collaborators instead of being sent
files, so [`07-1c-integration-brief.md`](07-1c-integration-brief.md) and
[`api-contract.yml`](api-contract.yml) are always the current versions rather
than an attachment that ages — that is the project's longest lead time and the
one worth removing friction from. And the documents render properly there,
tables and all, which is not true of a file sent by email.

---

## 9. The 1C conversation

**No test 1C is needed from the client.** `FakeOneCClient` is a complete stand-in and a
deliverable in its own right (doc 02 §6).

What the client's developers need, and what is needed from them:

1. **Send them the API contract now** so they can build in parallel:
   `manage.py spectacular --file api.yml`, or point them at `/api/docs`.
2. **They implement six endpoints we call:** stock for a list of products, the
   catalogue, one order by year + number, the list of open orders, the barcodes
   of a list of products, one barcode's product — and `POST /events`, where we
   send what the warehouse has done.
3. **They push to us:** `order.created`, `order.updated`, `order.deleted`
   (explicit — silence never means cancelled), and product events. We push our
   events to them (§3, *Events go to 1C*); they poll nothing.
4. **Ask them for:** their base URL, a shared secret, and their public IP so
   `/api/1c/**` can be restricted to it.
4a. **Tell them a product is a brand and an article, not an article** (`BR-90`).
   Their documents carry no brand column, so we read it from the first segment
   of the product name — nothing is asked of them and nothing waits on them. Two
   things do belong to them: `Q-7`, whether they hold the brand as a real field
   (a yes replaces a parse with an exact value), and the one item in §7a of the
   brief that only they can fix — **a product registered twice at goods-in
   splits their own stock figure across two records**, so the quantity they
   answer with can be half the truth and read on our screen as a shortage that
   is not there. Asking the stock call per brand and article, summed across
   duplicates, solves it on their side.
5. **Tell them explicitly: money must be sent as quoted decimals, not JSON
   numbers.** The system refuses numbers with a message naming the field and the
   article. Saying so upfront saves a round trip.
6. **UTF-8, both directions.** Raised by the user, and it is the one that will
   bite silently: 1C's older configurations and file exchange often use
   Windows-1251, and **Georgian does not exist in Windows-1251 at all**. Russian
   fits; Georgian cannot be represented. A customer name would arrive as
   mojibake or nothing, and the manager comments we send back would land the
   same way. Modern 1C:Enterprise 8.3 HTTP services handle UTF-8 fine, so this
   is configuration rather than a limitation — but unsaid, it surfaces as "your
   system does not read Georgian".
7. **Quantities are always in units, never packs (BR-58).** A scan of a
   twelve-pack sends `12`, not one box. The multiplier is expanded before the
   event is written.
8. **Events carry a unique key; a repeat must be ignored.** Our outbox re-serves
   anything unacknowledged, so after an outage 1C may see an event it has
   already acted on — particularly if an operator marked the order collected by
   hand in the meantime.

**On push versus polling — reversed 2 October 2026: the WMS sends.** See §3,
*Events go to 1C*. The paragraph below is the 23 August reasoning, kept as the
record of what was weighed. 1C polls our outbox every
five to ten seconds, so a completed order reaches them within ten seconds.
Pushing from our side would make that about one second, which changes nothing
for a warehouse, and it would need a route into the client's network plus retry logic —
which is the outbox again, on top of the outbox. The queue is the robust part
and it already exists. **If the client's developers would rather receive than poll**,
adding push is roughly half a day here and the queue stays as the safety net;
it is their call, not ours, since it depends on how their network is arranged.

**What happens while 1C is quiet**, since this is the question a manager will
ask: the two directions fail independently. If they stop *accepting events*, the
warehouse is unaffected — orders still arrive, pickers still pick, orders still
complete — 1C simply does not learn about it, and operators will mark orders
collected by hand until it is fixed. Nothing is lost: the events wait and are
delivered in order when the connection returns. If they stop *sending*, no new
orders arrive and the warehouse runs dry; `reconcile_orders` catches that within
thirty minutes by comparing open orders and alerting a manager.

`RealOneCClient` is 100% tested against a stand-in HTTP server, including
tolerating a trailing slash on their base URL, which somebody will paste from a
browser.

---

## 10. Known limitations

| Limitation | Notes |
|---|---|
| **Push notifications are not implemented.** | `firebase-admin` is not installed; `_push()` logs and returns. The rows are the real record and clients poll every 3 s, so nothing is lost. Plumbing is correct and tested. |
| **PDF export needs system libraries.** | WeasyPrint needs GTK, absent on Windows. Degrades to `501 PDF_RENDERER_UNAVAILABLE` in both languages; the spreadsheet export is unaffected. Works on the Linux VM. |
| **HSTS preload is off.** | Deliberate — preloading is hard to reverse. |
| **Georgian in Windows terminals.** | `curl -F` mangles Georgian form fields to cp1252. One seeded flawed record has permanently corrupted text from this. Use Python `requests` or `PYTHONIOENCODING=utf-8`. |
| **The manager app has a 1280 px minimum.** | Doc 05 §3.1. No responsive collapse — a manager assigning orders on a phone is not a use case, and pretending to support it would cost the density the screens need. |

---

## 11. Working agreements

Carried from this build. A new session should keep them.

### Code

- **Business rules live in `services.py` and nowhere else.** Views parse,
  authorize, call a service, serialize. Models hold data and constraints.
- **One stateful gate per pipeline.** Learned expensively on the scanner: two
  gates in series can never agree, because the upstream one advances its clock
  for reads the downstream one discards. Three defects came out of a
  "belt-and-braces" second copy of BR-72 before it was removed. A *stateless*
  guard — "one request in the air at a time" — composes safely; a second one
  holding a clock does not.
- **A callback a camera effect depends on must be stable.** `useMutation`
  returns a new object every render, so a callback closing over it changes
  identity every render — and an effect that owns a camera and sets state on
  success then restarts that camera in an endless loop. Reach the mutation
  through a ref.
- **Never `select_for_update()`** — a silent no-op on SQLite. Guarded by a test.
- **Never raw SQL outside migrations** — it is what keeps the PostgreSQL move a
  settings change.
- **No lazy in-function imports** unless a cycle genuinely requires it. A
  workaround left in place reads as a rule.
- **Every deviation gets a comment saying why**, because a comment describing
  something the code does not do is a trap — several such comments have been
  found and corrected in this build, including two written during it.
- **Declare enums as `ChoiceField`.** See §4.5.
- **Special characters are named constants**, never typed inline — the thousands
  separator, the Lari sign, the minus. One silently became the wrong character
  and only a test caught it.
- **Colour comes from `shared/src/ui/theme.css`, and red is not a decoration.**
  Both applications import that one file. Before using red for anything, read
  it: BR-84 makes a red flash the scanner's rejection signal, so red on a
  control means *stop*, and the primary action is black. `neutral` is the grey;
  `slate` is gone from the codebase entirely.
- **Contrast is measured, not eyeballed.** Doc 05 §6 asks for 4.5:1, and three
  failures had been sitting on screens for weeks because nobody had checked —
  see §5. Convert the computed colours in the browser and compare; the eye
  cannot tell 4.3 from 4.6.
- **A new Tailwind class used only in `shared/` needs no action, but a new
  *package* does.** Tailwind will not scan anything under `node_modules`, so any
  workspace package holding classes needs its own `@source` line in both apps'
  `globals.css`. `shared/src/ui/tailwind-source.test.ts` guards the existing
  one.

### Process

The user's stated preference: **build a whole screen, then review it.** Fix real
defects immediately without asking; batch design and product decisions until
there is something to look at.

- **Drive every screen against the running backend before reporting it done.**
  Nine of the bugs in §5 were found that way and none by a test.
- **Report in plain language.** The user's development knowledge is thin. Say
  what works, what broke, and what it means for pickers and managers. Skip tool
  names and file paths unless asked.
- **When the user questions something, check before answering.** Several of
  their questions have been correct bug reports — the duplicate forwarding, the
  raw identifiers, the missing "not damaged" path. One was a misreading and
  saying so plainly was the right answer.
- **The user drives the visual design.** Treat their visual feedback as
  authoritative. Two constraints are functional rather than cosmetic: pickers
  hold a phone one-handed in an aisle, and **Georgian text runs 15–20% longer
  than English**, so layouts must be built with real Georgian strings.

---

## 12. First steps for a new session

### The dev database was changed on 1 September 2026, and no diff says so

**Three changes were made to the running environment rather than to the
repository, so `git log` and `git diff` are both silent about them.** They are
recorded here because that is the only place they can be.

- **The four pending migrations were applied.** `integration.0002`,
  `orders.0006`, `orders.0007` and `picking.0005` had been written and committed
  but never run against `Backend/wms.sqlite3`, so the dev database's schema was
  behind its own models. The symptom was a **500 on `/api/me`** —
  `no such column: orders_order.completion_count` — which took the picker app
  down entirely and looked like a frontend fault from the browser. `migrate` is
  all it needed.

- **`Backend/backups/wms.sqlite3.before-migrate-20260901-002709` is that
  database as it stood beforehand.** It exists so the schema change is
  reversible; it is not a scheduled backup and nothing rotates it. Delete it
  once the migrations have been lived with. **A backup nobody knows the reason
  for is worse than no backup**, which is the whole reason this bullet exists.

- **Position 21 was claimed and then released.** It was claimed deliberately, to
  reach the scan screen for a design review, at a point when release was itself
  failing on the same missing column. It is `vacant` again. If BR-01 ever shows
  a position held by a picker who was not working, this is the shape of how that
  happens.

The general rule and the reason for the section: **an action that changes the
user's machine rather than the tree leaves no trace a later session can find.**
Migrations, seeds, claimed positions, deactivated accounts and stray processes
all belong here, written down at the time.

### The dev database was changed again on 2 October 2026

- **Three migrations were applied**: `catalog.0008` (1C as a barcode source,
  `barcodes_fetched_at`), `integration.0003` (`last_attempt_at`) and Mate's
  `returns.0005` (`client_uuid`). All three only add columns.
- **`Backend/backups/wms.sqlite3.before-1c-sync-20261002`** is the database as it
  stood beforehand, so the change is reversible. Delete it once lived with.
- **A manager account `qa-1c` was created to drive the screens, and closed**
  afterwards (BR-86) — twice, the second time for the people and dashboard
  changes.
- **`manage.py sync_1c` was run once** against the fake 1C: it delivered the ten
  events that had been waiting (nothing runs the worker under the dev servers),
  fetched barcodes for thirteen products and raised the seeded `GATES~NOBAR-77`
  gap. The QA accounts in the table below do not exist in this
  database any more — only `lasha`, the eight pickers and a closed `qa-redesign`.

### Two things about the environment that cost an hour

**The backend here is run with `--noreload`, and it will not pick up a single
backend change until it is restarted.** It looks alive and answers every
request, with code from whenever it was started. On 24 August 2026 that turned
into a runtime error on the manager's orders screen — a new frontend build
reading a field a two-hour-old API had never heard of — and the first instinct
was to go looking for the bug in the code that had just been written. There
isn't one; there is a stale process. Restart it after any backend change:

```bash
cd Backend && uv run manage.py runserver
```

Worth knowing about the schema endpoint while diagnosing this: `/api/schema` is
served by the **running** process, so comparing its output against the committed
`openapi.yml` says immediately whether the server is the code on disk.

**`pnpm` and `node` are not on the Bash tool's PATH on this machine.** Use
PowerShell for anything Node, prefixing the PATH:

```
$env:PATH = "C:\Program Files\nodejs;$env:APPDATA\npm;" + $env:PATH
```

**Do not sign in as `lasha` while the user is working.** BR-54 allows one device
per person, so signing in as them deletes their session and throws their browser
back to the login screen within three seconds — mid-typing, looking exactly like
a crash. It happened twice in this session and the user reported it as a bug.
Create a separate manager account for driving the screens, and deactivate it
afterwards (BR-86: never delete — the audit trail points at it).

There is a closed `qa-catalog` account already; reactivating it is one line.

**The accounts this build used**, all of which should be closed before launch
(BR-86 — deactivate, never delete):

| Account | Password | State |
|---|---|---|
| `qa-picker` | `aisle-trolley-42` | **active** — the user's own testing account |
| `qa-drive` | `drive-oils-88` | **active** — used for driving screens |
| `qa-manager` | `desk-manager-77` | closed; reactivate for a manager screen |
| `qa-catalog` | — | closed |

**Do not test a physical scan with a seeded barcode.** `seed --with-catalog`
generates plausible-looking numbers that cannot exist as printed symbols —
`4620000000012` has the wrong check digit and the pack codes are eleven digits,
which is not an EAN length. No scanner will ever read one. Add a code off a real
product through the manager's barcode screen instead.

1. Read this document, then doc 05 §2 — the picker app.
2. Verify the tree is green before changing anything:

```bash
cd Backend && uv sync && uv run manage.py migrate && uv run pytest
```

```bash
cd Frontend && pnpm install && pnpm test && pnpm typecheck && pnpm types:check && pnpm build
```

Expect **852 backend**, **184 in `shared/`** and **33 in `picker/`** passing.
`pnpm test` runs both frontend suites.

**Two suites can run at once** — the test database is named per process
(`237ffe4`), and the `-wal`/`-shm` beside it are swept at the end of the session
rather than left for the next run to trip over. It was not always so: two
sessions running `pytest` simultaneously used to share one file and report
hundreds of errors that were not regressions, in a shape convincing enough that
two people went looking for a regression that did not exist.

**Do not move the test database to `:memory:` if you ever do see locking
errors.** The suite refuses it — `test_the_test_database_is_a_real_file_not_memory`
in `tests/test_concurrency.py` — and `pyproject.toml` and that module's docstring
both explain why: in-memory SQLite does not reproduce the locking behaviour
BR-01 and BR-40 rest on. Doc 08 §4 has the fuller version, and the rest of what
goes wrong with several sessions in one tree.

**`pnpm typecheck` and `pnpm types:check` are different commands and the names
hide it.** `types:check` re-derives the generated contract from Django and fails
if it is stale; `typecheck` runs `tsc` over all three packages. Only the first
was in this list, so the second had never been run — and it failed on `master`
over a line from the initial commit. Both are here now, along with `pnpm lint`.

Note also that `-q` is in the backend's `addopts`, so `uv run pytest` prints no
`N passed` line. `uv run pytest --tb=no` does.

3. Start both servers (§1) and sign in before writing anything, so you know
   what already exists — **on your own account, not `lasha`**, for the reason
   above.
4. **The frontend has had a second pass since this list was written**, and its
   own handover is [`Docs/08-frontend-redesign.md`](08-frontend-redesign.md).
   Both applications are now on one design system, the rules are enforced by an
   ESLint rule rather than by remembering them, and **this repository has CI**
   at `.github/workflows/ci.yml` running everything in step 2 above. Doc 08
   **§3.0** is the ordered list of what is left on that side; its first item is
   where a frontend session should pick up.

5. **Everything doc 05 describes is built.** Go to **§7a** — the ordered plan,
   agreed with the user on 24 August 2026 — and start at the top. Nothing left
   is a screen. The next code is push delivery, the native app, browser tests, a
   QA pass, two enums and the Georgian corrections; everything else is the
   user's to do, and §7a says which is which.

   **The scanner is the part of this app that has produced the most bugs, and
   all of them were lifecycle rather than logic** — see §5. If it misbehaves,
   read `picker/src/components/ScanViewfinder.tsx` before changing anything: one
   camera at a time, serialised, and exactly **one** BR-72 gate, in the provider.
   A second gate downstream was tried and caused three separate defects.

   `qa-picker` / `aisle-trolley-42` is an active picker account for driving the
   app. **Deactivate it before launch** (BR-86: never delete). `qa-manager` and
   `qa-catalog` are already closed. Do not test with a seeded picker such as
   `gio` — `change-me-2026` is a temporary password, so the first thing that happens is
   the change gate, and satisfying it silently invalidates the credentials this
   document hands the next person.
5. Expect the backend to be missing a field doc 05 assumes — §6 lists seven
   already found. Add it, annotate rather than loop, and guard it with a
   query-count test.
6. Run `pnpm types:sync` after any backend change to a serializer, a URL, a
   response shape, or `ERROR_CATALOG`, and commit the result with that change.
