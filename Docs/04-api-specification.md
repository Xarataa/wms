# WMS — API Specification
## ტექნიკური დავალება: Backend API

**Revision 3** — 2026-08-25
**Derives from:** [`01-business-process.md`](01-business-process.md) Rev 7 ·
[`02-technical-specification.md`](02-technical-specification.md) Rev 3 ·
[`03-database-schema.md`](03-database-schema.md)

Base path `/api`. JSON in, JSON out, UTF-8. Django session cookie auth
(`httpOnly`, `Secure`, `SameSite=Lax`). Error envelope per doc 02, section 5.3.

**Guards** on every route: `A` = authenticated · `W` = picker · `M` = manager ·
`C` = clocked in (BR-70) · `S` = 1C shared secret.

---

## 1. Auth and shift

| Method | Path | Guards | Purpose |
|---|---|---|---|
| POST | `/auth/login` | — | Sign in. Deletes any existing session (BR-54). |
| POST | `/auth/logout` | A | Sign out. |
| POST | `/auth/password` | A | Self-service change (BR-85). |
| GET | `/me` | A | Current user, team, role, shift state, held position. |
| POST | `/shifts/clock-in` | A W | Open a shift. |
| POST | `/shifts/clock-out` | A W C | Close it. |

### POST /auth/login

```jsonc
// →
{ "username": "gio", "password": "…" }
// ← 200
{ "user": { "id": 4, "fullName": "გიორგი კ.", "role": "picker", "team": "oils" },
  "shift": null }
```

`403 ACCOUNT_DEACTIVATED` for an inactive account (BR-86).

**Two credentials with two lifetimes** (BR-96). The manager's browser gets a session cookie
good for a **week** — a desk in an office that locks at night. The picker's app asks for a
device token instead (`"issueToken": true`) and that lasts **90 days**, renewed on every day
the app is used, so a picker signs in once rather than every Monday. The renewal is rate-limited
to one write a day: sliding on every request would put a database write in front of every scan,
which is why the token had no `last_used_at` in the first place.

The long term is only safe because everything that should end a session still does, instantly:
`/auth/logout`, signing in anywhere else (BR-54), deactivation (BR-86), and a manager's password
reset (BR-95).

### GET /me

The picker app polls this on resume; it is the single source of truth for the lock banner.

```jsonc
{ "user": { "id": 4, "fullName": "გიორგი კ.", "role": "picker", "team": "oils" },
  "shift": { "id": 88, "clockedInAt": "2026-08-18T05:02:11.000Z" },
  "heldPosition": {                                   // BR-02 — null when free
    "positionId": 913, "orderId": 271, "orderNumber": "10002",
    "itemName": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
    "brand": "MOBIL", "article": "151776", "qtyRequired": 12, "qtyPicked": 5 },
  "stats": { "today": 18, "week": 112, "month": 460 } }
```

### POST /shifts/clock-out

`409 HOLDING_POSITION` while a pending position exists (BR-04), with the position in `details`
so the UI can offer to jump straight to it.

---

## 2. Orders and picking — picker

| Method | Path | Guards | Purpose |
|---|---|---|---|
| GET | `/orders` | A W C | List. `?scope=active\|past&view=team\|all&q=` |
| GET | `/orders/:id` | A W C | One order with positions. |
| POST | `/positions/:id/claim` | A W C | Claim (BR-01, BR-02). |
| POST | `/positions/:id/scan` | A W C | Record one scan (BR-03, BR-39, BR-40). |
| POST | `/positions/:id/not-found` | A W C | Report (BR-15, BR-75). |
| POST | `/positions/:id/insufficient` | A W C | Report (BR-18, BR-75). |

### GET /orders

`view=team` (default) applies BR-47; `view=all` is **read-only** (BR-55) and the server marks
every position `"claimable": false`. Sorted urgent-first then oldest-first (BR-71).

```jsonc
{ "orders": [
  { "id": 271, "orderNumber": "10002", "docYear": 2026,
    "customerName": "ირაკლი შანიძე",              // BR-38 — name, never the code
    "channel": "distributor", "driverName": "ლაშა ტესტაძე",
    "priority": "urgent", "receivedAt": "2026-08-18T07:21:00.000Z",
    "comment": "/ფასი 750/",                        // BR-41 — display only
    "myPositions": 2, "myCompleted": 0, "otherDepartmentItems": 2,
    "groupKey": "01000000001|2026-08-18",           // BR-10/BR-11
    "groupOrderNumbers": ["10002", "81344"] } ] }
```

`groupOrderNumbers` is how BR-11 stays presentational: the client shows one combined task while
each order keeps its own identity.

### GET /orders/:id

```jsonc
{ "id": 271, "orderNumber": "10002", "customerName": "ირაკლი შანიძე",
  "channel": "distributor", "driverName": "ლაშა ტესტაძე", "comment": "/ფასი 750/",
  "positions": [
    { "id": 913, "brand": "MOBIL", "article": "151776",
      "itemName": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
      "department": "oils", "qtyRequired": 12, "qtyPicked": 0,
      "status": "vacant", "claimable": true, "holderName": null,
      "hasBarcodes": true },
    { "id": 914, "brand": "AMC", "article": "FOF-10091", "itemName": "AMC - ფილტრი ზეთის - MB CLS",
      "department": "parts", "qtyRequired": 1, "qtyPicked": 0,
      "status": "pending", "claimable": false,
      "holderName": "Marco Rossi",                  // BR-01 — visible but locked
      "hasBarcodes": true } ] }
```

`hasBarcodes: false` renders the position disabled with a catalog-gap message (BR-61).

### POST /positions/:id/claim

```jsonc
// ← 200
{ "positionId": 913, "status": "pending", "qtyRequired": 12, "qtyPicked": 0 }
```

| Code | HTTP | When |
|---|---|---|
| `POSITION_ALREADY_HELD` | 409 | Lost the race. `details.holderName` included. |
| `PICKER_ALREADY_HOLDING` | 409 | BR-02. `details.heldPosition` included. |
| `WRONG_DEPARTMENT` | 403 | BR-12. |
| `ORDER_ASSIGNED_TO_OTHER` | 403 | BR-13. `details.assignedTo`. |
| `NO_BARCODES` | 422 | BR-61. |
| `NOT_CLOCKED_IN` | 403 | BR-70. |

### POST /positions/:id/scan

```jsonc
// →
{ "barcode": "4620000000036", "clientUuid": "5f3a…" }
// ← 200
{ "accepted": true, "multiplier": 12, "qtyPicked": 12, "qtyRequired": 12,
  "positionStatus": "completed", "orderCompleted": false }
```

`clientUuid` makes retries idempotent — replaying a scan whose response was lost returns the
**same** result rather than counting twice (doc 02 §9.1).

| Code | HTTP | When | UI |
|---|---|---|---|
| `WRONG_PRODUCT` | 409 | Barcode resolves to another product — a different brand counts (BR-90) | **Red flash**, nothing recorded (BR-03) |
| `OVER_QUANTITY` | 409 | Would exceed required (BR-40) | Red, message names the excess |
| `UNKNOWN_BARCODE` | 422 | Not in the catalog | Red, "unknown code" |
| `NOT_HOLDER` | 403 | Someone else holds it | Red |

```jsonc
// OVER_QUANTITY
{ "error": { "code": "OVER_QUANTITY",
  "message": "This pack is 8 more than the order requires.",
  "messageKa": "ეს შეკვრა შეკვეთაზე 8-ით მეტია.",
  "details": { "multiplier": 20, "qtyPicked": 0, "qtyRequired": 12, "excess": 8 } } }
```

This is BR-40's exact wording requirement: **the excess is named**, not only refused.

### POST /positions/:id/not-found · /insufficient

```jsonc
// insufficient →
{ "qtyFound": 7 }
// ← 200
{ "positionStatus": "blocked_short", "scansVoided": 5, "issueId": 44,
  "message": "დააბრუნეთ 5 ერთეული თაროზე.",
  "pickerReleased": true }
```

`scansVoided` is BR-75 made visible: any partial scans are voided, `qty_picked` resets to zero,
and **the response tells the picker how many units to put back**. The picker is released
immediately (`pickerReleased: true`).

---

## 3. Returns, flawed goods, return-to-shelf — picker

| Method | Path | Guards | Purpose |
|---|---|---|---|
| POST | `/returns/identify` | A W C | Resolve a barcode to a product (BR-25). |
| GET | `/returns/search?q=` | A W C | Find a product **by name**, for goods with no barcode (BR-94). |
| POST | `/returns/good` | A W C | Good return (BR-26). |
| POST | `/returns/flawed` | A W C | Flawed customer return (BR-27, BR-29). |
| POST | `/flawed/shelf-found` | A W C | Damage found in stock (BR-30). |
| GET | `/return-to-shelf` | A W C | Open tasks, any team (BR-49). |
| POST | `/return-to-shelf/:id/complete` | A W C | Mark done — no scan (BR-19). |

### POST /returns/identify

```jsonc
// → { "barcode": "4620000000012" }
// ← 200
{ "key": "MOBIL~151776", "brand": "MOBIL", "article": "151776",
  "itemName": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
  "multiplier": 1, "department": "oils" }
```

No order reference needed (BR-25). `422 UNKNOWN_BARCODE` if unresolvable.

**Three fields, and mixing them up is a shipped bug.** `key` identifies the product — brand and
article joined (BR-90) — and it is what `/returns/good` and `/returns/flawed` take back in their
`article` field. `brand` and `article` are the two halves a **person** reads. This response used
to carry the key in `article` and no `brand` at all, so the picker's returns screen printed
`MOBIL~151776` where a part number belongs: the fifth instance of the leak doc 06 §1 records
being fixed on four other endpoints, missed because this screen both displayed the field and
posted it back.

### GET /returns/search?q=

```jsonc
// ← 200
{ "total": 5,
  "items": [ { "key": "VARTA~AKB-560", "brand": "VARTA", "article": "AKB-560",
               "itemName": "VARTA - აკუმულატორი - 60Ah 540A",
               "multiplier": 1, "department": "parts" } ] }
```

BR-94, and the same item shape as `identify`, so one screen holds one type.

**Every word must match**, against the name, the brand, or the article, in any order: `mobil`
offers all of them and `mobil 10` narrows to the 10W40s. A single substring match cannot do
this — the catalogue spells it `MOBIL - 10W40 - …`, so the literal string `mobil 10` appears
nowhere and the second word emptied the result instead of narrowing it. Punctuation-only words
are dropped, so a name pasted back in still matches.

**Nothing is filtered out.** Not products without barcodes — they are the reason this exists —
and not discontinued ones either: a customer can hand back something 1C stopped selling last
year, and a warehouse that cannot record it has lost the unit rather than avoided the problem.

`multiplier` is always **1**: there is no barcode to read a pack size from, and guessing one is
how a single battery is recorded as twelve. An empty `q` answers `{"total": 0, "items": []}`
rather than the whole catalogue, whose first row would be one tap from being recorded as a
return. `total` comes back beside a page of 25, so a picker who has typed too little is told to
narrow rather than shown a page and left guessing.

### POST /returns/flawed · /flawed/shelf-found

`multipart/form-data`: `article` (the **product key**, from `identify` or `search`), `qty`,
`reason`, `photo` (JPEG/PNG ≤ 10 MB).
**Both fields are mandatory** (BR-29) — `400 PHOTO_REQUIRED` / `REASON_REQUIRED`.

The two endpoints differ only in `source`, which is what BR-30 turns on: `shelf_found` will be
signalled to 1C as a stock reduction on write-off; `customer_return` never touches stock.

---

## 4. Stock library — BR-33, BR-82

| Method | Path | Guards | Purpose |
|---|---|---|---|
| GET | `/stock?q=` | A (W or M) | Search by name, brand, or article. |

```jsonc
{ "items": [
  { "brand": "MOBIL", "article": "151776", "itemName": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
    "department": "oils", "totalStock": 240, "reservedStock": 36, "availableStock": 204,
    "unitPrice": "150.0000" } ],         // omitted entirely for pickers — BR-33
  "stockAsOf": "2026-08-18T09:14:22.000Z" }
```

`totalStock` is fetched **live from 1C per product** — brand and article together (BR-82,
BR-90) — and combined with locally computed
`reservedStock` (doc 03 §9.4). Names are searched via FTS5.

`503 ONEC_UNAVAILABLE` when 1C cannot be reached — the library is the only feature that depends
on it, and nothing on the picking path does.

**`unitPrice` is stripped for pickers** (BR-33) by the serialiser, not by the client.

---

## 5. Manager

### 5.1 Dashboard and pickers

| Method | Path | Purpose |
|---|---|---|
| GET | `/manager/dashboard` | Clocked-in pickers, what each holds, order counts, open issues, outbox health. |
| GET | `/manager/pickers` | All accounts with today/week/month counts (BR-34, BR-51). |
| POST | `/manager/pickers` | Create (BR-67). |
| PATCH | `/manager/pickers/:id` | Rename, change team, **deactivate** (BR-86). |
| GET | `/manager/pickers/:id` | Detail: KPI, shifts, recent activity. |
| POST | `/manager/pickers/:id/reset-password` | Temporary password for somebody locked out (BR-95). |

`DELETE` is deliberately absent — BR-86 permits deactivation only.

**`/reset-password` is the only response in this API that carries a live credential.**

```jsonc
// → (no body)
// ← 200
{ "password": "K7FQ-M3XT" }
```

BR-95. Eight characters in two spoken groups, drawn from an alphabet with no `I`, `O`, `0` or
`1` — a manager reads this across a warehouse floor to somebody who then types it on a phone.
It is **returned once and stored nowhere readable**: there is no endpoint that reads it back,
and losing it means resetting again, which is cheap and is the right trade against keeping a
password somewhere it can be looked up. It is never written to the audit log.

Three things happen besides the new password. `mustChangePassword` is set, so the account is
unusable until the person replaces it — two people know this password from the moment it
exists, exactly as for a new hire. **Both credentials are revoked**, unlike BR-85's
self-service change, which keeps the token alive for the device doing the changing: here the
person doing the changing is not the one holding the phone, and a live token would leave a lost
handset answering as them. And the request body is empty on purpose — letting a manager type
the temporary password would put a guessable one on a phone that stays signed in for months.

`409 CANNOT_RESET_SELF` for your own account: being able to call this means being signed in,
and a signed-in person has BR-85, which proves it is them. `403 ACCOUNT_DEACTIVATED` for a
closed one — a password would not let them in, so issuing one would leave a manager thinking
the problem was fixed. Any manager may reset any other account, **including the other
manager's**, which is the point: the client has two and no other way back in.

### 5.2 Orders

| Method | Path | Purpose |
|---|---|---|
| GET | `/manager/orders` | All orders, any status, filterable. |
| POST | `/manager/orders/:id/assign` | `{ "userId": 4 }` or `{ "userId": null }` (BR-74). |
| POST | `/manager/orders/:id/priority` | `{ "priority": "urgent" }` (BR-08). |
| POST | `/manager/positions/:id/force-release` | Return a pending position to vacant (BR-06). |
| POST | `/manager/positions/:id/complete` | `{ "comment": "…" }` — close a position that cannot be scanned (BR-88). |

Force-release voids nothing — it only clears the holder — and pushes a `force_released`
notification to the affected picker.

**`/complete` takes no quantity, and that is the point.** The position closes at `qtyRequired`;
a `qty` in the body is ignored rather than honoured. It answers one situation — the goods are
at the shelf and the barcode will not read — because *not found* and *short* are both
reportable by the picker without a scan. The comment is mandatory (`COMMENT_REQUIRED`), a
position that is already completed or queued for return-to-shelf is refused
(`POSITION_NOT_CLAIMABLE`), the holder is released and notified, and the day's count appears
in the dashboard's `attention` block.

**There is no route for the human end of BR-91, and that is deliberate.** An order line
naming a shared article with no brand in its name is recorded under no brand. It therefore
carries **no barcodes**, so `BR-61` blocks it at claim time and raises it to the manager when
the order arrives, and `BR-89`'s existing link is how a manager says which product it is —
after which the position is pickable through that product's codes, in both directions.

A dedicated endpoint was specified here and then not built. It would have been a **second
stateful gate** in a pipeline that already has one, which doc 06 §11 warns about and which has
cost this codebase three scanner defects. `BR-61` and `BR-89` already do this job together, and
they are already tested.

**Assignment reserves only what the assignee can pick** (BR-13). Their reach is their own team
plus `ორივე`; the rest of a mixed order stays with the team it routes to, or nobody could pick it
and BR-48 would leave the order unfinishable. Within that reach the order **disappears from every
other picker's list** — it is not shown as locked, because it is not work they are waiting on.

`409 ASSIGNEE_CANNOT_PICK_IT` when the chosen picker's team matches nothing in the order. The
manager's row carries `departments` so the control can offer only the names that will be accepted.

**Reassigning mid-pick releases the previous holder** and notifies them (BR-74). Nothing is
voided — the scans and the count stay with the position, as with a force-release.

### 5.3 Issue queues — BR-16, BR-17

| Method | Path | Purpose |
|---|---|---|
| GET | `/manager/issues?type=not_found\|insufficient_qty&status=` | **Two separate pages.** |
| POST | `/manager/issues/:id/forward` | `{ "comment": "…" }` (BR-16). |

`400 COMMENT_REQUIRED` if the comment is empty — BR-16 requires one.

Forwarding sets `status = 'forwarded'` **and enqueues a `discrepancy_forwarded` event for 1C**
in the same transaction (BR-16), so the operator sees which line has a problem without leaving
1C. Resolution arrives later and automatically, when the matching order update lands (BR-17).

A discrepancy reaches 1C **only through this endpoint**, never when the picker first reports
it. The manager stays the filter (BR-87). Forwarding again after an edited comment increments
`forward_count` and emits a further event.

### 5.4 Flawed items — BR-56

| Method | Path | Purpose |
|---|---|---|
| GET | `/manager/flawed?status=` | Register, both sources. |
| POST | `/manager/flawed/:id/write-off` | `{ "comment": "…" }` — comment mandatory. |
| POST | `/manager/flawed/:id/not-flawed` | `{ "comment": "…" }` — the report was mistaken. |
| GET | `/manager/flawed/:id/photo` | Stream, or `410 PHOTO_PURGED` after 14 days (BR-79). |

Write-off is terminal (BR-56, D-12): no vendor-return, repair, or discount-resale transitions
exist. For a `shelf_found` item it enqueues a `stock_write_off` outbox event.

`/not-flawed` is a **correction, not a disposal**, so D-12 still holds: nothing leaves the
warehouse and no stock moves at the moment of the decision. It does two things beyond changing
the status. It **raises a return-to-shelf task** for the item's quantity (BR-93) — reporting
damage means the picker took the unit off the shelf, so clearing the register alone leaves
sellable goods standing in the damaged-goods area. And it decides, from the item's `source`,
whether shelving that task will credit 1C: a cleared `customer_return` does, exactly as BR-26's
good return does, and a cleared `shelf_found` does not, because BR-57's deduction happens on
write-off and this item was never written off. **Nothing reaches 1C until a picker completes
the task** — the same trade BR-26 makes at the counter, so the unit is not orderable while it
is still in the corner.

The two outcomes refuse each other: `409 ALREADY_WRITTEN_OFF` and `409 ALREADY_DISMISSED`.

### 5.5 Catalog — BR-36, BR-37, BR-61

| Method | Path | Purpose |
|---|---|---|
| GET | `/manager/articles?filter=unreviewed\|no-barcode\|shared-article\|all&q=` | Three work lists that matter. Answers `total` beside a capped page. |
| PATCH | `/manager/articles/:key` | `{ "department": "oils" }` → sets `departmentReviewed = 1`. |
| GET | `/manager/barcodes/export` | The department mapping (BR-46) beside the barcodes held from 1C, as Excel. |

**Barcodes are read from 1C (BR-37) and never edited here.** Each article row carries its
`barcodes` list, read-only. The single-barcode add and remove, the spreadsheet import, its
history and the "unfiled" list were removed on 2 October 2026; a wrong code is corrected in 1C.

**`:key` is the product key — brand and article, joined by `~`** (BR-90), so
`/manager/articles/JAPKO~1234`. The tilde is unreserved in RFC 3986 and needs no encoding.
It is one opaque path segment as far as every route is concerned; the article alone was never
enough to name a product and these routes used to assume it was.

**`filter=unreviewed`** is the BR-36 safety net: a product seen for the first time defaults to
`parts` and lands here until a human confirms it. **`filter=no-barcode`** is the R-10 list —
products that will block a position the moment one is ordered. **`filter=shared-article`** is
the BR-90 list: articles carried by more than one brand. Nothing is wrong with them, and they
are worth a manager's eye because they are the only rows where a line's brand has to be read
(BR-91) and therefore the only rows that can ever stop and ask.

### 5.6 Reports — BR-33, BR-43

| Method | Path | Purpose |
|---|---|---|
| GET | `/manager/reports?from=&to=` | The report (doc 01 §14). |
| GET | `/manager/reports/export.xlsx` | Excel. |
| GET | `/manager/reports/export.pdf` | Print-formatted PDF. |

```jsonc
{ "from": "2026-08-01", "to": "2026-08-18",
  "completedOrders": 412, "itemsSold": 5218,
  "totals": { "net": "22570.00", "vat": "3444.00" },
  "revenueByChannel": [
    { "channel": "distributor", "driverName": "ლაშა ტესტაძე",
      "net": "18450.0000", "vat": "2815.2000" },
    { "channel": "shop", "net": "4120.0000", "vat": "628.8000" } ],
  "movements": [
    { "brand": "MOBIL", "article": "151776", "itemName": "MOBIL - 05W40 …",
      "qtySent": 240, "qtyReturnedGood": 3, "qtyFlawed": 1 } ] }
```

**A report a manager clears as `not_flawed` counts as damage nowhere.** It is a
correction, not a disposal, so the unit was never damaged — the report was. A cleared
**customer return** is counted in `qtyReturnedGood` instead, on the day it arrived rather
than the day it was cleared, because BR-93 credits 1C's stock for it and a movement audit
that disagrees with what 1C was told is worth less than none. A cleared **shelf-found** unit
appears in neither column: nothing came back from anywhere. Write-offs and undecided reports
both still count in `qtyFlawed`.

**This can change a figure for a day already past**, when the decision comes days after the
report. That is what a correction is.

> **Money on the wire — decided 22 August 2026.** Every amount is a **quoted decimal string**
> (`"150.0000"`, four decimal places), never a JSON number and never a scaled integer. Revision 1
> of this document specified E4 integers (`unitPriceE4: 1500000`); that was dropped in favour of
> the storage rule in doc 02 §5.1, which the backend implements with DRF's
> `COERCE_DECIMAL_TO_STRING`. It is also the format 1C sends us, so money keeps one shape from
> their system to the screen. **Parse with a decimal library at the render boundary — never with
> `parseFloat`.**

**`totals` is summed on the server**, and the screen must not add the rows up itself: doc 05
§3.10 requires these figures to reconcile line-for-line against a 1C printout, and a total
computed in a browser eventually disagrees with the exported spreadsheet over identical
data — at which point a manager stops trusting both numbers.

Amounts are **post-discount, VAT-inclusive, with VAT shown separately** (BR-43) — computed from
the price snapshot on each position (BR-42), never from live prices, so an issued report never
changes. Manager-only (BR-33).

---

## 6. Live updates: polling

Revision 2 replaced server-sent events with polling. Django serves SSE only under ASGI, and at
10 users polling is both cheaper and more robust. See
[document 02, section 3.3](02-technical-specification.md#33-polling-instead-of-server-sent-events).

| Endpoint | Polled by | Interval |
|---|---|---|
| `GET /me` | Picker app | 3 s. Carries `heldPosition`, so a manager force-release appears within 3 s |
| `GET /orders?scope=active` | Picker app | 3 s in the foreground, paused when hidden |
| `GET /manager/dashboard` | Manager app | 3 s |
| `GET /manager/issues`, `/manager/flawed` | Manager app | 10 s |

**Every polled endpoint supports `ETag`.** The client sends `If-None-Match`, and an unchanged
resource answers `304 Not Modified` with no body. The steady state therefore costs one indexed
read and a hash.

```
GET /api/orders?scope=active
If-None-Match: "a3f19c2e"
→ 304 Not Modified
```

Polling pauses when the page is hidden (`visibilitychange`) and resumes with an immediate fetch
on focus, so a phone in a pocket costs nothing.

---

## 7. 1C integration

### 7.1 Inbound: 1C posts to the WMS

| Method | Path | Guards |
|---|---|---|
| POST | `/1c/webhook` | S |

Headers: `X-Idempotency-Key` (required, BR-64) · `X-Signature` (HMAC-SHA256 of the raw body
with the shared secret, BR-66).

```jsonc
{ "eventType": "order.updated",
  "sentAt": "2026-08-18T09:14:22+04:00",
  "order": {
    "guid": "a3f1…",                 // preferred key if available
    "docYear": 2026, "docNumber": "10002",
    "orderDate": "2026-08-18",
    "customerCode": "01000000001", "customerName": "ირაკლი შანიძე",
    "salesAgent": "გიორგი ფიფია",     // BR-07
    "driverName": "ლაშა ტესტაძე",    // BR-07 — present ⇒ distributor
    "comment": "/ფასი 750/",
    "lines": [
      { "article": "151776",                                  // BR-60 — half the join key
        "name": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ (157302)", // BR-91 — the brand is
                                                                //   its first segment
        "brand": "MOBIL",                                       // optional; preferred when sent
        "unit": "ცალი", "quantity": 12,
        "unitPriceGross": "150.0000",                          // BR-44 — three fields
        "discount": "60.00",
        "amountNet": "1740.00" } ] } }
```

**Event types:** `order.created` · `order.updated` · **`order.deleted`** (BR-63 — mandatory;
silence never implies deletion) · `product.created` · `product.updated` ·
`product.discontinued`.

`order.updated` always carries the **full order**, not a delta (BR-81).

**Processing.** Insert into `inbox_events` first; a key that was already **applied** returns
`200 {"status": "duplicate"}` and does nothing (BR-64), while one whose earlier attempt left
an `error` — or never set `processed_at` at all — is **processed again**, against the payload
stored the first time. A key that has been seen is not a message that has been applied, and
reading the two as one turns any intake failure into an order lost in silence.
**Resolve each line to one product first** (BR-90, BR-91): by article where
that article carries a single product, and by the brand in the line's name where it carries
more than one. A line that resolves to no product, or to more than one, does not fail the
payload — the order is accepted and the position is **blocked for the manager** to name the
product, exactly as a catalog gap is (BR-61). Then diff by product (BR-60) and apply doc 01
Flow 6. A payload containing the same **product** twice is **rejected** with
`409 DUPLICATE_ARTICLE` and raised to the manager
(BR-45) — never guessed at, because an ambiguous diff can produce a return-to-shelf task for
the wrong line.

### 7.2 Outbound: the WMS sends to 1C

`POST {1C base}/events` with `{"events": [...]}`, signed with `X-Signature`, at most 100 per
request, oldest first (BR-62). 1C answers `{"accepted": [ids]}`; a `200` with no list is the
whole batch, and anything not accepted is sent again from the same place, in the same order,
with a wait that doubles from 5 seconds to 5 minutes. Sent by `manage.py sync_1c --loop`, never
from a request. Doc 07 §4 is the 1C-facing version. **The old `GET /1c/outbox` and
`POST /1c/outbox/ack` no longer exist.**

The same worker reads barcodes from 1C — `POST {1C base}/barcodes` for an order's products and
`POST {1C base}/barcode-lookup` for a code scanned before anybody asked (BR-37, doc 07 §5.5).

### 7.3 Reconciliation — BR-65, R-9

| Method | Path | Guards | Purpose |
|---|---|---|---|
| GET | `/1c/reconcile/open-orders` | S | WMS open orders, for 1C to compare. |
| POST | `/1c/reconcile/resync` | S | `{ "docYear":…, "docNumber":… }` — 1C asks the WMS to re-pull one order. |

Webhooks lose messages silently, and with no polling on the inbound side nothing would notice
(R-9). The `reconcile-orders` job compares both sides every 30 minutes and raises a manager
alert on divergence.

### 7.4 The unit-translation boundary — BR-58

**Every outbound quantity is in individual sellable units.** Multipliers are expanded before the
event is written to the outbox.

```jsonc
// order_completed — the trailing number is the collection count (BR-05
// completion reverses, so one order can be collected more than once)
{ "eventId": 5512, "eventType": "order_completed",
  "idempotencyKey": "order-completed-271-1",
  "occurredAt": "2026-08-18T11:02:44.000Z",
  "order": { "docYear": 2026, "docNumber": "10002" },
  "lines": [
    { "brand": "MOBIL", "article": "151776", "quantityPicked": 12 },  // one 12-box scan → 12
    { "brand": "AMC", "article": "FOF-10091", "quantityPicked": 50 }  // 2×20-box + 10 → 50
  ],
  "completedBy": [ { "userId": 4, "fullName": "გიორგი კ." } ] }
```

**1C is never told a box was involved** (BR-58, doc 01 §3.2). The scan history that produced
`12` lives in the `scans` table; the boundary sees only the total.

**`discrepancy_forwarded`** (BR-16) tells the operator which line to fix:

```jsonc
{ "eventId": 5513, "eventType": "discrepancy_forwarded",
  "idempotencyKey": "discrepancy-44-forward-1",      // BR-87: forward_count in the key
  "occurredAt": "2026-08-18T09:31:07.000Z",
  "order": { "docYear": 2026, "docNumber": "10002" },
  "line": { "brand": "MOBIL", "article": "151776",
            "itemName": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4l",
            "quantityRequired": 12, "quantityFound": 7 },
  "problem": "insufficient_qty",                     // or "not_found"
  "reportedBy": { "userId": 4, "fullName": "Giorgi K." },
  "reportedAt": "2026-08-18T09:22:41.000Z",
  "managerComment": "Only 7 on the shelf. Reduce the line or remove it.",
  "forwardedBy": { "userId": 2, "fullName": "Nino M." } }
```

**Every outbound event carries `brand` beside `article`** (BR-90), because the article alone
does not name a product on our side and will not on theirs either. Where a product was
registered twice in 1C (BR-92), the pair is also the only thing that can be summed across both
records — see doc 07 §7a, which is 1C's to resolve.

The pair identifies the line without ambiguity, because one product appears at most once per
order (BR-45). The operator therefore knows exactly which line to change or delete.

Other events: `stock_return_good` `{ article, quantity }` (BR-26) and `stock_write_off`
`{ article, quantity, reason }` for `shelf_found` items only (BR-30, BR-57).

**All three are signals.** A person in 1C posts the realization and the write-off document —
the WMS never creates 1C documents (BR-73).

### 7.5 Stock lookup — the only outbound call

```
POST {ONEC_BASE_URL}/stock
  { "products": [ { "brand": "MOBIL", "article": "151776" },
                  { "brand": "AMC",   "article": "FOF-10091" } ] }
→ { "stock": [ { "brand": "MOBIL", "article": "151776", "quantity": 240 } ],
    "asOf": "2026-08-18T13:14:22+04:00" }
```

Called only when the Stock Library is used (BR-82). 3-second timeout, no retry, `503` to the
client on failure.

> **Open — Q-2.** Whether `quantity` is physical units or already net of 1C's own reservations.
> If the latter, subtracting `reservedStock` double-counts. **Confirm before M7.**

---

## 8. Error codes

| Code | HTTP | Rule |
|---|---|---|
| `NOT_CLOCKED_IN` | 403 | BR-70 |
| `ACCOUNT_DEACTIVATED` | 403 | BR-86 |
| `PICKER_ALREADY_HOLDING` | 409 | BR-02 |
| `POSITION_ALREADY_HELD` | 409 | BR-01 |
| `WRONG_DEPARTMENT` | 403 | BR-12 |
| `ORDER_ASSIGNED_TO_OTHER` | 403 | BR-13 |
| `WRONG_PRODUCT` | 409 | BR-03 |
| `OVER_QUANTITY` | 409 | BR-40 |
| `UNKNOWN_BARCODE` | 422 | BR-37 |
| `NO_BARCODES` | 422 | BR-61 |
| `NOT_HOLDER` | 403 | BR-01 |
| `HOLDING_POSITION` | 409 | BR-04 |
| `COMMENT_REQUIRED` | 400 | BR-16, BR-56 |
| `PHOTO_REQUIRED` | 400 | BR-29 |
| `DUPLICATE_ARTICLE` | 409 | BR-45 — the same **product** twice; two brands sharing an article is legal |
| `IMPORT_HAS_REJECTIONS` | 409 | BR-37 |
| `ASSIGNEE_CANNOT_PICK_IT` | 409 | BR-12, BR-13 |
| `ONEC_UNAVAILABLE` | 503 | BR-82 |
| `PHOTO_PURGED` | 410 | BR-79 |

Each carries `message` (English) and `messageKa` (Georgian) from the server, because only the
server knows the interpolated values — the holder's name, the excess quantity, the number of
units to re-shelve.

---

## 9. Non-functional

- **Rate limits: none, including on sign-in.** A throttle of 10 login attempts / 15 min / IP was
  built and then **removed on 4 September 2026** on the user's instruction. The warehouse is on
  one connection, so every phone and both desks share an IP: eight pickers fumbling a password at
  the start of a shift locked *each other* out, and the person it stopped was never an attacker.
  A wrong password is always `401 INVALID_CREDENTIALS`, never `429`, however many times it is
  tried. `RATE_LIMITED` stays in the error catalogue for any endpoint that later wants it.
  Scans have no rate limit either, because a fast picker is the goal.
- **Payloads:** 1 MB JSON, 10 MB multipart.
- **Timeouts:** 3 s to 1C, 30 s request ceiling.
- **Logging:** every request logged with user, route, duration, outcome; every domain rejection
  logged with its rule code, so `OVER_QUANTITY` frequency per picker is measurable — the
  detectable signal for R-12.
- **`GET /health`:** database write probe, outbox depth, oldest undelivered event, last
  successful 1C contact.
