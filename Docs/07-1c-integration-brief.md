# WMS ↔ 1C — what the 1C side has to do

**For:** the client's 1C developers and administrator
**From:** the WMS side, which is built and running against a simulator
**Date:** 25 August 2026 · revised 2 October 2026 — events are sent to you
(§4), and barcodes are read from you (§5.5, §5.6)

The warehouse system is finished and has been developed against a complete
stand-in for 1C, so everything below has already been exercised end to end —
against a fake, but through the real code paths, signatures and all. What is
left is to point it at the real thing.

**Two properties hold everywhere and are worth reading before anything else:**

- **This project never writes documents in 1C.** The WMS *signals* that an order
  was collected, that stock came back, that something was written off. **A
  person in 1C posts the realization and the write-off.** Nothing here creates a
  1C document, and nothing here should be given permission to.
- **Boxes stop at this boundary.** The warehouse scans cases and packs; 1C only
  ever receives **individual sellable units** (`ცალი`). A picker scanning one
  12-box sends `12`, never `1`. 1C is never told a box was involved.
- **We identify a product by brand *and* article, never by the article alone.**
  Two manufacturers stamp the same part number on different parts — JAPKO
  `1234` and FEBI `1234` are two different brake pads. Your documents carry no
  brand column, so **we read the brand from the first segment of the product
  name**, which your operators write consistently: `JAPKO - ფილტრი ზეთის`,
  `BAYRO - 05W20 - BXL SP - 12X1ლ`. **Nothing is asked of you for this** — but
  §7 asks whether you hold the brand as a real field, because sending it would
  be better than us reading it.

---

## 1. What we need from you

| # | What | Why |
|---|---|---|
| 1 | **Base URL** of your HTTP service, e.g. `https://1c.example.com/wms` | The four calls in §5 are made against it |
| 2 | **Shared secret** — one string, ≥ 32 characters | Signs every request in both directions (§2) |
| 3 | **Your public IP address** | The `/api/1c/**` routes are restricted to it, in addition to the secret |
| 4 | **A test 1C instance** | Otherwise integration testing runs against live orders, which nobody should do |
| 5 | **Answers to the four questions in §7** | One changes what a number on screen means; one is about product identity |

Send items 1–3 as soon as they exist; nothing can be connected without them.

---

## 2. Rules that apply to every message

**Transport.** HTTPS only.

**Signature.** Every request in both directions carries
`X-Signature: <hex>` — the **HMAC-SHA256 of the raw request body**, keyed with
the shared secret, hex-encoded lower case.

> **For a `GET` the body is empty**, so the signature is the HMAC of the empty
> string. This catches people out; it is not optional.

**Idempotency.** Every webhook you send carries `X-Idempotency-Key`, unique per
event. If we have **applied** that key we answer `200 {"status": "duplicate"}`
and do nothing. Replay freely — that is what the key is for.

> **A key we have seen is not the same as a message we have applied.** If an
> earlier delivery of that key failed on our side — we refused it, or we threw —
> the next delivery is **processed again**, and you get the real answer rather
> than `duplicate`. So a retry heals a failure on our side instead of hiding it,
> and a payload we can never accept keeps being refused for as long as you keep
> sending it, rather than being reported as accepted from the second delivery
> onwards.
>
> **The key names the message.** A retry reprocesses the payload we stored the
> first time, not the body of the retry, so a corrected payload needs a **new
> key** — sending different content under a used key does nothing.

**Encoding — the one that bites silently. UTF-8 in both directions, always.**

Older 1C configurations and file exchange often default to **Windows-1251**,
which holds Russian perfectly and **cannot represent Georgian at all** — not as
a wrong character, as no character. A customer name would arrive as nothing, and
the Georgian manager comments we send back would land the same way. Modern
1C:Enterprise 8.3 HTTP services handle UTF-8 correctly, so this is configuration
rather than a limitation — but unsaid, it surfaces as *"your system does not
read Georgian"*.

**We refuse it by name rather than letting it through.** A request declaring
`Content-Type: application/json; charset=windows-1251` is answered:

```jsonc
{ "error": { "code": "NON_UTF8_PAYLOAD",
             "message": "Send the body as UTF-8. Georgian cannot be represented in windows-1251.",
             "messageKa": "..." } }
```

An **undeclared** cp1251 body fails too — the bytes are not valid UTF-8 — but as
a parse error, which is less helpful. Declare the charset, or send UTF-8 and
declare nothing.

**Note what this guard cannot do.** If your side stores or exports in cp1251,
the Georgian is already gone before the request is built. No check here recovers
it. The fix is entirely at the source: **the HTTP service, the JSON writer and
the string handling in between all have to be UTF-8.**

**Reading our responses.** Everything we send is UTF-8, as JSON requires. Our
`Content-Type` is `application/json` with no charset parameter, because JSON
defines no such parameter — decode as UTF-8 unconditionally rather than looking
for one.

**The field names are ours, and they are case-sensitive.** `docNumber`,
`customerName`, `unitPriceGross`. Your configuration's own names — Russian,
Georgian or otherwise — are yours; the mapping between them and these is the
integration. **Do not serialize a 1C object straight to JSON**, because you will
get your metadata's property names and we will not recognise a single one of
them.

**The *values* may be in any language, and that is a separate question.**
Article codes, product names, customer names, driver names and comments are
treated as opaque text and stored exactly as they arrive. Cyrillic article codes
are fine. Georgian customer names are fine. What matters is only the encoding
below.

**Money — please read this before writing the serializer.** Every amount is a
**quoted decimal string**: `"150.0000"`, not `150.0`. A JSON *number* is a
float, and a float has already lost precision by the time anything can inspect
it. **We refuse floats outright**, with a message naming the field and the
article, rather than accepting a value that is quietly wrong. Integers are exact
and therefore accepted.

**Timestamps** carry a time zone: `"2026-08-18T09:14:22+04:00"`.

---

## 3. What you send us — webhooks

```
POST  {WMS}/api/1c/webhook
Headers:  X-Idempotency-Key: <unique per event>
          X-Signature: <hmac of the raw body>
          Content-Type: application/json; charset=utf-8
```

Six event types. **`order.updated` always carries the full order, never a
delta** — we diff it against our own copy, matching lines by product, which is
brand **and** article (see the third property above).

### 3.1 `order.created` / `order.updated`

```jsonc
{
  "eventType": "order.updated",
  "sentAt": "2026-08-18T09:14:22+04:00",
  "order": {
    "guid": "a3f1…",                       // optional but preferred — see §7
    "docYear": 2026,                        // required
    "docNumber": "10002",                   // required, resets each year
    "orderDate": "2026-08-18",              // required, YYYY-MM-DD
    "customerCode": "01000000001",          // optional
    "customerName": "ირაკლი შანიძე",        // required — pickers see the name, never the code
    "salesAgent": "გიორგი ფიფია",           // optional — used to detect the channel
    "driverName": "ლაშა ტესტაძე",          // optional — present means distributor
    "comment": "/ფასი 750/",                // optional — displayed, never parsed
    "lines": [
      {
        "article": "151776",                // required — half the join key
        "name": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",  // required — we read the
                                            //   brand from the first segment
        "brand": "MOBIL",                   // optional — send it if you have it (§7, Q-7).
                                            //   Preferred over the parsed name when present
        "quantity": 12,                     // required, whole number, individual units,
                                            //   at least 1 — see below
        "unit": "ცალი",                      // optional, defaults to ცალი
        "unitPriceGross": "150.0000",       // quoted decimal
        "discount": "60.00",                // quoted decimal
        "amountNet": "1740.00"              // quoted decimal, post-discount, VAT-inclusive
      }
    ]
  }
}
```

**The channel is inferred, not sent.** A `driverName` means distributor; a
`salesAgent` containing `მაღაზია` with no driver means shop. If that inference
is ever wrong for a real order, tell us — it is one rule in one place.

**One product may appear at most once per order.** A payload naming the same
**brand and article** twice is **rejected** with `409 DUPLICATE_ARTICLE` and
raised to a manager, rather than guessed at: an ambiguous diff can produce a
return-to-shelf task against the wrong line.

**The same article under two different brands is two products and is accepted.**
An order carrying JAPKO `1234` and FEBI `1234` is ordinary and loads normally.

**One case we will hold and ask about.** If an article is shared by two brands
in our catalogue and a line's name does not clearly name one of them, we do not
guess — the position is blocked and a manager picks the product before anyone
can pick the goods. You will see nothing different; the order is accepted either
way.

### 3.2 `order.deleted` — mandatory, not optional

```jsonc
{ "eventType": "order.deleted",
  "order": { "docYear": 2026, "docNumber": "10002" } }
```

**Silence never means deletion.** With webhooks, "cancelled" and "the message
was lost" look identical, and an order that quietly stops arriving would sit on
the warehouse floor forever. If a picker has already collected part of it, we
raise return-to-shelf tasks for those units and then remove the order.

### 3.3 `product.created` / `product.updated` / `product.discontinued`

```jsonc
{
  "eventType": "product.updated",
  "product": {
    "article": "151776",
    "name": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
    "brand": "MOBIL",                       // optional — see §7, Q-7
    "unit": "ცალი",
    "unitPrice": "150.0000",
    "isDiscontinued": false
  }
}
```

**A line is removed by leaving it out, never by sending it with `quantity: 0`.**
Each update carries the whole order (§3.1), so absence *is* the removal — and the
WMS refuses a quantity below 1 rather than guessing which you meant. A fractional
quantity is refused too: it used to be truncated, so an order for a part-case
silently became an order for whole ones. Both come back as
`400 VALIDATION_ERROR` naming the article, and the order is not applied.

**Barcodes are not sent in product events.** 1C holds them, and the WMS asks
for them through §5.5 and §5.6 when it needs them — so a barcode field in a
product payload is ignored rather than half-used.

**`isDiscontinued` is the field that decides, and leaving it out means "no
change".** Send it on every product event and the WMS records exactly what you
send: `true` retires the product, `false` puts it back on sale. Omit it and the
WMS keeps whatever it already had — except on `product.discontinued`, where the
event type says it by itself.

Nothing else can retire or reinstate a product. In particular a
`product.updated` that does not mention the field will **not** put a
discontinued product back on sale, which is what would otherwise happen every
time a price changed.

### 3.4 What we answer

| Answer | Meaning |
|---|---|
| `200 {"status": "accepted", …}` | Processed |
| `200 {"status": "duplicate"}` | Already applied this idempotency key; nothing done. A key whose earlier delivery **failed** is processed again instead, so you get the real answer |
| `400 IDEMPOTENCY_KEY_REQUIRED` | The header was missing |
| `401 INVALID_SIGNATURE` | Signature missing or wrong |
| `409 DUPLICATE_ARTICLE` | One article twice in one order |
| `400 VALIDATION_ERROR` | Named field is wrong — e.g. money sent as a number |
| `400 NON_UTF8_PAYLOAD` | The body declared a charset that cannot hold Georgian |

Every failure carries the same envelope, in both languages:

```jsonc
{ "error": { "code": "DUPLICATE_ARTICLE",
             "message": "…", "messageKa": "…",
             "details": { } } }
```

---

## 4. What we send you — `POST {base}/events`

**We send; you poll nothing.** Everything the warehouse does is written to a
queue on our side, in the same database transaction as the action itself, and
we deliver it to **one endpoint you build**. No timers, no loops and no record
of what you have received are needed on your side.

```
POST {base}/events
X-Signature: <HMAC-SHA256 of the raw body>
Content-Type: application/json; charset=utf-8

{ "events": [ { "eventId": 5512, "eventType": "…", "idempotencyKey": "…",
                "occurredAt": "2026-08-18T11:02:44.000Z", /* … */ }, … ] }
```

Your answer:

```jsonc
{ "accepted": [5512, 5513] }
```

**The rules, all enforced on our side:**

- **At most 100 events per request, oldest first.**
- **Ids in `accepted` are delivered.** A `200` with no list at all counts as the
  whole batch.
- **Everything else is sent again, from the same place and in the same order**:
  events left out of the list, any status other than `200`, no answer, or a
  timeout. Nothing is skipped — the next request starts at the oldest event you
  have not accepted.
- **The wait between attempts grows** — 5, 10, 20, 40 seconds and so on, up to
  five minutes — until you answer.
- **Answer within 3 seconds.** We wait no longer.
- **After an outage you may see an event you have already acted on** —
  particularly if an operator marked the order collected by hand meanwhile.
  Every event carries `idempotencyKey`; ignore a repeat.

**One event you refuse holds up the ones behind it**, because order is kept.
If an event can never be accepted, tell us: the dashboard shows the queue
growing and the managers are alerted after 30 minutes.

Four event types, and nothing else will ever appear:

### `order_completed` — every position collected

```jsonc
{ "eventId": 5512, "eventType": "order_completed",
  "idempotencyKey": "order-completed-271-1",
  "occurredAt": "2026-08-18T11:02:44.000Z",
  "order": { "docYear": 2026, "docNumber": "10002" },
  "lines": [ { "brand": "MOBIL", "article": "151776", "quantityPicked": 12 },
             { "brand": "AMC", "article": "FOF-10091", "quantityPicked": 50 } ],
  "completedBy": [ { "userId": 4, "fullName": "გიორგი კ." } ] }
```

> **An order can be collected more than once, so expect this event more than
> once.** If you append a line to an order we have already reported collected,
> the order reopens on the warehouse floor and is collected again — and you get
> a second `order_completed` for it, numbered `…-271-2`. The trailing number is
> the collection count, the same way `discrepancy-44-forward-1` is numbered.
>
> **Each event restates the whole order**, every collected line with the
> quantity picked, so there is no delta to apply: act on the latest one you have
> received. Events are sent oldest first, so they cannot arrive out of order.

`quantityPicked` is **individual units**. The 50 above may have been two 20-boxes
and ten singles; 1C is not told that.

**This is a signal, not a document.** A person posts the realization.

### `discrepancy_forwarded` — a manager is asking the operator to fix a line

```jsonc
{ "eventId": 5513, "eventType": "discrepancy_forwarded",
  "idempotencyKey": "discrepancy-44-forward-1",
  "occurredAt": "2026-08-18T09:31:07.000Z",
  "order": { "docYear": 2026, "docNumber": "10002" },
  "line": { "brand": "MOBIL", "article": "151776",
            "itemName": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
            "quantityRequired": 12, "quantityFound": 7 },
  "problem": "insufficient_qty",                 // or "not_found"
  "reportedBy": { "userId": 4, "fullName": "გიორგი კ." },
  "reportedAt": "2026-08-18T09:22:41.000Z",
  "managerComment": "თაროზე მხოლოდ 7-ია. შეამცირეთ ხაზი ან წაშალეთ.",
  "forwardedBy": { "userId": 2, "fullName": "ნინო მ." } }
```

**Where this should appear inside 1C is your call** — a note on the order, a task
for the operator, a list. We send the same event either way; the operator has to
notice it. See §7.

When the operator corrects the order and it reaches us as `order.updated`, the
discrepancy **closes itself**. No manager ever closes one by hand.

The key ends in `-forward-1`, `-forward-2`… A manager who edits the comment and
forwards again produces a **new** event rather than a silent duplicate.

### `stock_return_good` — a customer's return went back on a shelf

```jsonc
{ "eventId": 5514, "eventType": "stock_return_good",
  "idempotencyKey": "return-shelved-88",
  "occurredAt": "…", "brand": "MOBIL", "article": "151776", "quantity": 1 }
```

**Sent when the bottle reaches the shelf, not when it reaches the counter.**
Telling 1C at the counter makes the unit orderable while it is still standing
there, and the picker sent to fetch it finds an empty shelf.

### `stock_write_off` — damaged goods found on a shelf

```jsonc
{ "eventId": 5515, "eventType": "stock_write_off",
  "idempotencyKey": "write-off-31",
  "occurredAt": "…", "brand": "MOBIL", "article": "151776", "quantity": 2,
  "reason": "ჩამოვარდნილია, ჩამოტეხილი საცობი" }
```

Only for damage **found in warehouse stock**. A flawed *customer return* is not
sent: those units left stock when they sold, so there is nothing to deduct.
Again: a person posts the write-off document.

---

## 5. What we call on you — six endpoints

All `POST`, all against your base URL, all signed with `X-Signature` exactly as
§2 describes. **3-second timeout**; `/events` (§4) is retried by us, the others
are not. The first four are below; §5.5 and §5.6 are the barcodes.

### 5.1 `POST {base}/stock` — the only call on the warehouse's critical path

```jsonc
// →
{ "products": [ { "brand": "MOBIL", "article": "151776" },
                { "brand": "AMC",   "article": "FOF-10091" } ] }
// ←
{ "stock": [ { "brand": "MOBIL", "article": "151776", "quantity": 240 } ],
  "asOf": "2026-08-18T13:14:22+04:00" }
```

**We ask per brand and article, not per article**, because the article alone
does not identify a product — see the third standing property at the top of this
document. Echo both back on every row so we can match the answer to the question.

**If a product was registered twice** (§7a), this is where it shows: an answer
drawn from one of the two records reports part of the stock, and a manager reads
a shortage that is not there. **Answering per brand and article — summing across
duplicate records — fixes it on your side**, and is the reason this call is
shaped this way.

Called **only** when somebody opens the stock library, for the products on
screen. **The WMS keeps no stock ledger of its own** — nothing is copied, so
nothing drifts. See the question in §7 about what `quantity` means.

### 5.2 `POST {base}/catalog` — the full product list

```jsonc
// → {}
// ←
{ "products": [ { "article": "151776",
                  "name": "MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ",
                  "brand": "MOBIL",          // optional — see §7, Q-7
                  "unit": "ცალი", "unitPrice": "150.0000",
                  "isDiscontinued": false } ] }
```

Used to populate the WMS once at the start, and to re-sync if needed. **This is
the call that tells us how many articles are shared by two brands**, which is
the one number nobody has yet — the only products where an order line's brand
has to be read.

### 5.3 `POST {base}/order` — one order, re-requested

```jsonc
// → { "docYear": 2026, "docNumber": "10002" }
// ← { "order": { …exactly the shape in §3.1… } }
```

Answer `{"order": null}` if it does not exist.

### 5.4 `POST {base}/open-orders` — everything you consider open

```jsonc
// → {}
// ← { "orders": [ { "docYear": 2026, "docNumber": "10002", "guid": "a3f1…" } ] }
```

Used by a job that runs every 30 minutes and compares both sides. **This is the
only thing that notices a lost webhook**: without it, a message that never
arrived looks exactly like an order that was never created, and the warehouse
runs dry with nobody knowing why.

### 5.5 `POST {base}/barcodes` — the barcodes of a list of products

**1C holds the barcodes and their pack sizes; the WMS asks for them.** Called
shortly after an order arrives, for the products on it — never inside your own
webhook call, and never while a picker is waiting.

```jsonc
// →
{ "products": [ { "brand": "MOBIL", "article": "151776" } ] }
// ←
{ "barcodes": [
    { "brand": "MOBIL", "article": "151776", "barcode": "4607012345678", "multiplier": 1 },
    { "brand": "MOBIL", "article": "151776", "barcode": "4607012345685", "multiplier": 4 } ] }
```

- **`multiplier` is how many units one scan of that code counts**: 1 for a
  bottle, 4 for a box of four. A whole number of at least 1; we refuse anything
  else rather than count the wrong number of bottles. Left out, it means 1.
- **Send every code a product has**, including the old one of a reprinted box
  that is still on the shelf beside the new one. One product may have several.
- **One barcode belongs to one product.** If you ever name another product for a
  code we hold, your answer wins.
- A product with no barcode is simply absent from the answer. The warehouse then
  cannot pick it — a scan is the only proof the right box was taken — and a
  manager is told.

### 5.6 `POST {base}/barcode-lookup` — which product is this barcode?

For a code scanned before anybody asked about it: a customer's return, damaged
goods found on a shelf, or a box on an order whose codes we fetched earlier.

```jsonc
// → { "barcode": "4607012345685" }
// ← { "brand": "MOBIL", "article": "151776", "multiplier": 4 }
//   or, when 1C does not know the code: { "product": null }
```

---

## 6. Reconciliation — what we expose to you

```
GET  {WMS}/api/1c/reconcile/open-orders     # our open orders, for you to compare
POST {WMS}/api/1c/reconcile/resync          # {"docYear": 2026, "docNumber": "10002"}
```

`resync` asks us to re-pull one order from you through §5.3 — the repair when the
two sides disagree about a single order.

---

## 7. Four questions we need answered

**Q-2 — the one that changes a number on a screen.** In §5.1, is `quantity` the
**physical** quantity in the warehouse, or does it **already exclude 1C's own
reservations**? The WMS subtracts its own reservations to show "available". If
1C has already subtracted its, we are double-counting and the number shown to a
manager is wrong. One line changes either way — but we have to know which.

**Q-1 — the order key.** Document numbers reset each year, so we key on
**(year, number)**. If 1C can also expose a stable **GUID** per order, send it
in `guid` and we will prefer it: it survives renumbering and makes every later
update unambiguous.

**Q-6 — where should a forwarded discrepancy appear inside 1C?** A note on the
order, a task for the operator, or a separate list? We send the same event
regardless; the question is what makes the operator actually see it.

**Q-7 — do you hold the brand as a real field?** Somewhere in
`Справочник.Номенклатура` — `Производитель`, `Бренд`, `Торговая марка`, a
separate catalogue, an additional attribute — or does the brand exist only
inside the product name?

**Nothing waits on this answer.** We read the brand from the first segment of
the name and that works today. But if you hold it as a field, sending it in
`brand` on every order line and product event is strictly better: exact instead
of parsed, and immune to a name being reformatted. It slots into the same place
and changes nothing else. If you send it, we prefer it.

---

## 7a. One thing that is yours to fix, and we cannot

We were told the same product is sometimes **registered twice at goods-in** — a
delivery arrives, someone enters it, and it ends up with a second 1C code
alongside the first. Both stay live and both carry stock.

**On our side this is harmless.** We key on brand and article, never on your
code, so both registrations resolve to one product with one set of barcodes.
The warehouse never sees it.

**On your side it is not harmless, and we cannot reach it:**

- **The stock figure splits.** When we ask §5.1 for a product's quantity, an
  answer drawn from one of the two records reports part of the stock. A manager
  reads it as a shortage that is not there. **If your stock endpoint can answer
  per brand and article rather than per record, that solves it** — otherwise it
  needs cleaning up in 1C.
- **The realization has two records to choose between.** Our `order.collected`
  event names the article and the quantity; which of the two duplicates gets
  credited is decided by whoever posts the document.

Neither is visible from the warehouse, which is why it is written down here.

---

## 8. The machine-readable contract

Everything above is generated from the running code as an OpenAPI document:

```
Docs/api-contract.yml
```

or, live from a running server, `GET /api/schema` and a browsable version at
`/api/docs`. Where this brief and that file ever disagree, **the file is
right** — it is generated, and this was written by hand.

---

## 9. A note on what happens while 1C is quiet

Worth knowing, because a manager will ask. **The two directions fail
independently.**

If 1C stops **accepting events**: the warehouse is unaffected. Orders still arrive,
pickers still pick, orders still complete. 1C simply does not learn about it, and
operators mark orders collected by hand until it is fixed. **Nothing is lost** —
the events wait in the queue and are delivered in order when the connection
returns.

If 1C stops **sending**: no new orders arrive and the warehouse runs dry. The
reconciliation job in §5.4 catches that within thirty minutes and alerts a
manager.

The stock library in §5.1 is the only screen that fails outright when 1C is
unreachable — it says so, and nothing on the picking path is affected.
