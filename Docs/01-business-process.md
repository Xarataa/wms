# The client warehouse management system: business process

**Revision 8** · 2 October 2026 — barcodes are held in 1C and read from it; the WMS sends its
events to 1C rather than waiting to be polled

This document describes how the client's warehouse works and how the warehouse management system
(WMS) must support it. The database schema, the API, and the user interface all derive from
this document. If a later design document contradicts this one, this document wins until
someone revises it.

---

## Read this first

**If you have 5 minutes**, read [What the client does](#what-the-client-does) and
[How the system works](#how-the-system-works).

**If you're about to write code**, read [Business rules](#business-rules). Each rule has a
stable ID such as `BR-40`. Cite these IDs in schema and API design. IDs are never reused or
renumbered.

**If you're about to propose a change**, read [Decisions](#decisions) first. Those 18
questions are settled. Reopen one only with new information.

### Document map

| Section | Answers |
|---|---|
| [What the client does](#what-the-client-does) | Who the customer is and what they sell |
| [The problem](#the-problem) | Why this system is worth building |
| [System boundary](#system-boundary) | What the WMS owns, and what 1C owns |
| [People](#people) | Who uses the system |
| [Vocabulary](#vocabulary) | Terms used throughout |
| [Data](#data) | The objects, with real field examples |
| [Departments](#departments) and [Barcodes](#barcodes) | The data set only the WMS holds, and the one it reads from 1C |
| [How the system works](#how-the-system-works) | 12 end-to-end flows |
| [Status transitions](#status-transitions) | State machines |
| [Business rules](#business-rules) | All 88 rules |
| [Stock](#stock) · [Reports](#reports) · [Screens](#screens) | Supporting detail |
| [Decisions](#decisions) · [Risks](#risks) · [Open questions](#open-questions) | Project state |

### Sources

| Source | What it contributed |
|---|---|
| The original pitch deck | The original pitch: problems, architecture, targets |
| Five real 1C orders | Real field structure, discounts, VAT, channel markers |
| A hand-built pick sheet | The hand-built consolidation spreadsheet this system replaces |
| An AI Studio prototype | Interaction design. Not a reference implementation. See [Appendix C](#appendix-c-the-ai-studio-prototype) |
| Six rounds of stakeholder interviews | Everything else |

---

## What the client does

The client sells auto parts and oils from a warehouse in Tbilisi.

The company stocks oils, filters, batteries, tires, and vehicle parts. Brands in the sample
data include MOBIL, LUBRATECH, BAYRO, FEBI, JAPKO, AMC, Blue Print, Truckteck, URBAN, and
DEHA.

Customers fall into three groups: private individuals identified by personal ID, companies
identified by tax ID, and shops. Sales agents write every order into 1C.

**Warehouse size:** 8 pickers, split 3 on oils and 5 on parts, plus 2 managers. The company
stocks a moderate number of distinct products in high quantities.

### Two sales channels

| Channel | What happens |
|---|---|
| **Shop** (`მაღაზია`) | The customer collects at the counter. Staff hand the goods over immediately. |
| **Distributor** | Staff load the goods onto a truck with a named driver for delivery along a route. Orders accumulate through the day until the truck leaves. |

The 1C document has no channel field. The WMS infers the channel from the driver and sales
agent fields. See `BR-07`.

---

## The problem

### What happens today

Each morning the manager:

1. Prints the day's orders from 1C.
2. Writes the driver's name by hand across each sheet, then sorts the sheets into piles. The
   sample documents show "გაგა" and "ემო" written this way.
3. Builds a consolidation spreadsheet by hand: one sheet per driver, per department, per day.
   Articles form the rows, customers form the columns, and a total column sits at the right.

Pickers then collect against the **aggregate total**, ticking items off with a pen. Afterward,
someone divides the goods into per-customer piles from memory.

### Four problems this causes

| # | Problem | Consequence |
|---|---|---|
| 1 | **Paper cannot verify anything.** The correct item and a similar one look identical on a printed line. | Errors reach the customer instead of surfacing in the warehouse. |
| 2 | **Stock records drift from reality.** Nobody records returns and damage at the moment they happen. | Purchasing decisions, customer promises, and invoices all rest on numbers that describe a warehouse that does not exist. |
| 3 | **Nobody measures picking.** No record shows who picked what, or who caused a given error. | Managers cannot manage performance, trace mistakes, or target training. |
| 4 | **Manual counting costs hours.** Staff count by hand before loading, and stocktakes stop the warehouse. | 15 to 20 minutes per check, unmeasured and unmanaged. |

### The split step matters most

Scan verification at the shelf achieves nothing if a person then divides 87 bottles into four
customer piles from memory. That division is where wrong deliveries start.

The WMS removes the step rather than automating it. See [decision D-2](#decisions).

### Targets

| Measure | Today | Target |
|---|---|---|
| Picking error rate | 1% to 3% (industry benchmark, not measured at the client) | Below 0.5% |
| Stock accuracy | Not measured | 99% or better, live |
| Time to train a picker | Days | Hours |
| Traceability | Spread across the shift | Every action attributed to a person and a time |
| Manager's consolidation spreadsheet | Built by hand each morning | Removed |

The "today" figure for error rate comes from an industry benchmark, not from measurement at
The client, because nobody measures it. That gap is part of the problem. Establishing the real
baseline belongs to phase one.

---

## System boundary

```
┌──────────────────────────────────────────────────────────────────┐
│  1C 8.3, custom configuration               SOURCE OF TRUTH      │
│  Finance · customers · orders · prices · discounts · stock       │
│  Realization documents · invoices · write-offs                   │
│  The operator works here, never in the WMS.                      │
│  the client's own 1C developers build and maintain this side.           │
└──────────────────────────────────────────────────────────────────┘
        │  orders, order updates, deletions, products
        ▼                        ▲  completion events, stock events, stock queries
┌──────────────────────────────────────────────────────────────────┐
│  WMS                                        THIS PROJECT         │
│  Task assignment · scan verification · discrepancy handling      │
│  Returns and flawed goods · live oversight · KPI · reports       │
│                                                                  │
│  Holds one data set that exists nowhere else:                    │
│    • brand, and the product-to-department mapping                │
│  Keeps a copy of the barcodes it has read from 1C                │
│                                                                  │
│  Holds no stock ledger. Only reservations.                       │
└──────────────────────────────────────────────────────────────────┘
        │  pick tasks, scan verification, alerts, push notifications
        ▼
┌──────────────────────────────────────────────────────────────────┐
│  WAREHOUSE FLOOR                                                 │
│  Picker · Android phone with camera scanning · shelf · box       │
└──────────────────────────────────────────────────────────────────┘
```

This project never modifies 1C. the client's own 1C developers write the 1C side of the integration,
outside this project's control. Every call to 1C therefore sits behind a single adapter
interface. See [risk R-1](#risks).

**One data set lives only in the WMS**: the product-to-department mapping. It needs a
management screen, backups, and export. **The barcodes and their pack sizes live in 1C**; the
WMS reads them and keeps a copy to scan against. See [Barcodes](#barcodes).

### How the two systems talk

| Direction | Mechanism | Reason |
|---|---|---|
| **1C to WMS** | 1C posts JSON webhooks for: order created, order changed, order deleted, product created, product renamed, product discontinued. | 1C sits inside the client's network and can make outbound calls without configuration. |
| **WMS to 1C** | The WMS sends its pending events to **one 1C endpoint** (`POST {base}/events`), at most 100 at a time, oldest first, and sends again whatever 1C does not accept: order collected, good return, write-off, and **forwarded discrepancy**. | 1C needs no timers, loops or delivery state. Events wait safely in the WMS while 1C is not answering and go out in order when it returns. |
| **Barcodes** | The WMS asks 1C for the barcodes of an order's products once it has arrived, and looks up a code nobody has asked about the first time it is scanned. | 1C already holds them. Scanning reads the WMS's copy, so it never waits on 1C. |
| **Stock lookup** | The WMS calls 1C per product, on demand, when someone opens the stock library. | No bulk copy, so no drift. See [Stock](#stock). |

### What the WMS sends to 1C

The WMS sends four kinds of event, and nothing else. Each one waits in the outbox until 1C
accepts it.

| Event | Sent when | Contains | Rule |
|---|---|---|---|
| **Order collected** | Every position in the order reaches complete | Order reference, and each article with the quantity picked **in individual units** | `BR-05`, `BR-58` |
| **Good return** | A picker scans a returned item as good and shelves it | Article, quantity | `BR-26` |
| **Write-off** | A manager writes off a flawed item **found on the shelf** | Article, quantity, reason | `BR-57` |
| **Forwarded discrepancy** | A manager forwards a *not found* or *insufficient quantity* report | Order, article, problem type, quantities, picker, manager comment | `BR-16` |

Two limits apply to all four:

- **They are signals, never documents.** A person in 1C posts the realization, the write-off,
  and any order correction. The WMS never creates a document in 1C. See `BR-73`.
- **They are written before they are sent.** Each event is recorded in the same transaction
  as the warehouse action, then delivered by a background process — never from inside a
  picker's request. See `BR-62`.

The integration contract must include these five properties, covered by `BR-62`
through `BR-66`:

- **Explicit deletion events.** With webhooks, silence and deletion look identical. A canceled
  order that stops appearing, with no event to say so, would sit on the warehouse floor
forever.
- **An idempotency key on every message**, so a replay causes no harm.
- **A reconciliation endpoint**, so the WMS can re-request one order's state and compare its
  open orders against 1C's.
- **Authentication**: HTTPS plus a shared secret that signs each request body.
- **UTF-8 throughout** for Georgian text, and timestamps that carry a time zone.

### Boxes stop at the boundary

This property matters more than any other part of the integration.

> **Boxes exist only between the shelf and the WMS database. The 1C boundary carries
> individual sellable units and nothing else.**

1C records orders in individual units. A customer who buys 12 bottles buys twelve pieces, not
one box. A picker can satisfy that line by scanning the 12-box once. The barcode catalog
resolves that code to *that article times 12*, and the WMS reports **12 individual bottles**
to 1C. 1C has no concept of a box and must never receive one. See `BR-58`.

```
   PHYSICAL SCAN            BARCODE CATALOG            SENT TO 1C
   ─────────────            ───────────────            ──────────
   one 20-box               article × 20               article, qty 20
   one 12-box               article × 12               article, qty 12
   one bottle               article × 1                article, qty 1
   two 20-boxes + 10        20 + 20 + 10               article, qty 50
```

A picker can fill an order for 50 with 50 single scans, or two 20-boxes plus 10 singles, or
any other combination that sums to 50. 1C receives `50` in every case. A 20-box scanned
against an order for 12 gets rejected as 8 over. See `BR-40`.

---

## People

| Role | Works in | Responsibilities |
|---|---|---|
| **Picker** | Android phone, on the floor | Physical work only: claim a position, find the item, scan it, report problems, scan returns, shelve good returns, flag damaged goods, complete return-to-shelf tasks. |
| **Manager** | Desktop browser | Assign orders, set priority, handle discrepancies, manage the flawed-items register, maintain the department mapping, view the barcodes read from 1C, create picker accounts, run reports, force-release stuck positions. The client has 2 managers. |
| **Operator** | **1C only. Never signs in to the WMS.** | Edits orders, adjusts invoices, resolves forwarded discrepancies, posts realizations and write-offs. Forwarded discrepancies arrive inside 1C. Their edits reach the WMS as order updates. |

The WMS has **no operator interface** and **no administrator tier above manager**. See
[decision D-1](#decisions) and `BR-67`.

Every picker belongs to exactly one team: oils (3 people) or parts (5 people).

---

## Vocabulary

| Term | Meaning |
|---|---|
| **Article** (`არტიკული`) | The part number printed on 1C documents: `151776`, `10599`, `20K39`, `FOF-10091`. Formats vary by brand, so treat it as an opaque string. **Not unique on its own** — two brands routinely stamp the same number on different parts. See `BR-90`. |
| **Brand** (`ბრენდი`) | The manufacturer: `JAPKO`, `FEBI`, `MOBIL`, `BAYRO`, `AMC`. **Brand and article together identify a product**, which is how the whole auto-parts trade identifies one. 1C sends no brand field; the brand is the first segment of the product name. See `BR-91`. |
| **Position** | One line of an order: a product plus a required quantity. The atomic unit of work. |
| **Pending**, or **yellow** | A position that a picker has claimed and is collecting. Everyone can see it, but it stays locked and shows the holder's name. |
| **Department** | A product attribute the WMS owns, with three values: `ზეთები` (oils), `ნაწილები` (parts), `ორივე` (both). Does not exist in 1C. |
| **Team** | A picker grouping: oils or parts. |
| **Channel** | `Shop` or `Distributor`, inferred from the 1C document. See `BR-07`. |
| **Driver** (`მძღოლი`) | Named on distributor orders. The unit the physical warehouse organizes around. |
| **Multiplier** | How many sellable units one barcode represents. A bottle is 1; a case is 4, 12, or 20. |
| **Discrepancy** | A picker-raised report: item not found, or insufficient quantity. |
| **Flawed items register** | The record of written-off damaged goods, with manager comments. |
| **Return to shelf** | A task the WMS creates when units are off a shelf and have to go back: 1C removed or reduced work a picker already collected, a customer handed something back over the counter, or a manager cleared a flawed report. |
| **Pick group** | Several distributor orders for one customer on one day, displayed as a single task. |

---

## Data

### Product

**1C supplies** the article, name, unit of measure, and price. **The WMS adds** the brand, the
department and the barcodes.

**A product is a brand and an article together, never an article alone.** See `BR-90`.

Facts from the sample documents that constrain the model:

- **The unit of measure is always `ცალი` (piece)** in every sampled document.
- **One `ცალი` is one sellable bottle or unit, never a case.** `MOBIL - 05W40 - SUPER 3000 X1
  - 4X4ლ` at 150.00 per `ცალი` means one 4-liter bottle. The `4X4ლ` describes the case it
  ships in. A `200ლ` drum also counts as one `ცალი`.
- **Pack configuration appears as free text inside the name**: `12X1ლ`, `4X4ლ`, `60ლ`, `200ლ`.
  **Never parse it.** Pack sizes belong in the barcode catalog as structured data.
- **The brand is the first segment of the name**, before the first ` - `. **the client confirms this
  is their convention**, and six of six sampled documents follow it: `JAPKO - ფილტრი ზეთის`, `BAYRO - 05W20 - BXL SP - 12X1ლ`,
  `MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ`, `AMC - ფილტრი ზეთის - MB CLS`. **Read the first
  segment only.** A name may carry further brand-like words further along —
  `JAPKO - ფილტრი ჰაერის - HYUNDAI SONATA 2014+ KIA OPTIMA 2015+ 2.4` names three
  manufacturers and belongs to the first. Searching the whole string finds all three. See
  `BR-91`.
- Quantities are whole numbers.
- **Product names rarely change.** When one does, 1C notifies the client and someone updates the WMS
  record by hand. Discontinued products get canceled in the WMS too.

### Order

| Field | Example | Notes |
|---|---|---|
| Document number | `10002` | **Resets each year**, so it cannot serve as a key alone. See `BR-68`. |
| Date | `18 აგვისტო 2026` | |
| Customer code | `01000000001`, `400000001`, `000000001` | Personal ID, company tax ID, or internal code. Cannot change after the order exists. |
| Customer name | `ირაკლი შანიძე`, `შპს ვოლტი` | **Shown to pickers instead of the code.** See `BR-38`. |
| Sales agent (`სავაჭრო აგენტი`) | `მაღაზია1`, `გიორგი ფიფია` | Discrete field. Used only to detect the channel. |
| Driver (`მძღოლი`) | `ლაშა ტესტაძე` | Discrete field. Present on distributor orders, empty on shop orders. |
| Comment (`კომენტარი`) | `/ფასი 750/` | Discrete field. Can contain the real agreed price. Displayed, never parsed. See `BR-41`. |
| Lines | | See the next table. |
| Totals | `სულ: 350.00`, `მათ შორის დღგ: 53.39` | VAT-inclusive, with VAT shown separately. |

Customer data arrives inside each order. 1C sends no separate customer master. **1C does not
send priority**; the manager sets it. See `BR-08`.

### Position, or order line

| Field | Example |
|---|---|
| **Article** | `151776`. Half of the join key, and not enough on its own |
| Name | `MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ (157302)`. **Carries the brand in its first segment** |
| **Brand** | `MOBIL`, resolved from the name. The other half of the join key |
| Quantity required and picked | `2`, and `0` rising to `2` |
| Unit | `ცალი` |
| Gross unit price, discount, net amount | `150.0000`, `60.00`, `240.00` |
| Department | Resolved through the mapping |
| Status | See [Status transitions](#status-transitions) |
| Holder | Picker ID and name, once claimed |

**One product appears at most once per order.** A payload that names the same **brand and
article** twice gets rejected and raised to the manager instead of guessed at. See `BR-45`.
The same article under two different brands is two products and perfectly legal.

### Other objects

- **Discrepancy**: type, position, picker, timestamp, quantity required, quantity found,
  manager comment, forwarding state, resolution state.
- **Flawed item record**: product, source, picker, timestamp, defect reason, photo, manager
  comment.
- **Return-to-shelf task**: order reference, product, quantity, completion state.
- **Picker account**: username, password, name, team, active flag, clock-in records, position
  counts.

---

## Departments

**1C does not record which team a product belongs to. That knowledge exists only in people's
heads.** The WMS owns this mapping, and the manager maintains it.

| Department | Routes to | Examples |
|---|---|---|
| **`ზეთები`** (oils) | Oils team | Engine oils, antifreeze, barrels and drums |
| **`ნაწილები`** (parts) | Parts team | Filters, batteries (`აკუმულატორი`), everything else |
| **`ორივე`** (both) | **Both teams.** First picker to claim wins. | Tires, and anything shared |

No separate category exists for barrels or tires. Barrels count as oils. Tires count as
`ორივე`.

A product with no mapping defaults to `ნაწილები` and appears on a review list. See `BR-36`.

The routing table must be data-driven, not hard-coded.

> **Watch for this.** An oil product added to 1C defaults to parts and lands in the wrong
> queue. The manager's catalog screen must list **unreviewed products** separately, so a person
> confirms the department instead of the default standing unchallenged.

---

## Barcodes

**Barcodes and their pack sizes live in 1C. The WMS reads them.** Decided 2 October 2026: the client's
1C already holds every product's codes, so the warehouse walk-through and the import
spreadsheet this section used to describe are no longer needed.

- **What 1C holds, per code**: the product (brand and article) and the **multiplier** — how
  many sellable units one scan of that code counts. A bottle is `1`, a twelve-pack is `12`.
- **When the WMS reads them.** Shortly after an order arrives, for the products on it, and
  never while a picker waits. A code nobody has asked about yet — a customer's return, or a
  box on an order fetched earlier — is looked up in 1C the first time it is scanned, once.
- **Scanning reads the WMS's copy**, so it is as fast as before and does not depend on 1C
  being reachable.
- **One product may have several codes for one pack size** — a reprinted box beside the old
  one on the shelf. 1C sends both and both scan. See `BR-39`.
- **One barcode never maps to two products.** If 1C names another product for a code the WMS
  holds, 1C's answer replaces it. See `BR-80`.
- **A product 1C has no barcode for cannot be picked** (`BR-61`), and a manager is told as soon
  as 1C's answer is in. The fix is in 1C.
- **Matching an order line to barcodes by product name is forbidden.** The join is brand and
  article (`BR-60`, `BR-90`).
- **Nothing in the WMS adds, edits or deletes a barcode.** The manager can see each product's
  codes, read-only.

### Products with no manufacturer barcode

the client's own codes in the form **`WMS-<brand>-<article>-<pack size>`**, encoded as **Code128 or
QR, never EAN-13** (`BR-69`), are recorded in 1C like any other barcode. The picker app's
scanner reads them.

> The scan-verification guarantee now rests on 1C's barcode records. See [risk R-6](#risks).

---

## Prices, discounts, and VAT

The sample documents establish three facts:

- **Line-level discounts exist as separate fields**: gross unit price, amount before discount,
  discount, net amount. Order 10002 shows `150.00 → 300.00 → −60.00 → 240.00`.
- **Totals are VAT-inclusive with VAT shown separately**: `სულ: 350.00`,
  `მათ შორის დღგ: 53.39`.
- **A hand-agreed price can appear in the free-text comment.** Order 10003 prints `870.00` but
  charges `750.00`, with the comment `/ფასი 750/`.

Rules `BR-41` through `BR-44` cover these.

---

## How the system works

### Flow 1: An order arrives

1. 1C posts the order to the WMS webhook.
2. The WMS determines the channel: a driver name means distributor; a sales agent containing
   `მაღაზია` with no driver means shop. See `BR-07`.
3. The WMS resolves each line to **one product** — by article, and by the brand in its name
   where the article is shared (`BR-91`) — then to a department, and routes it to the matching team
   queue or queues.
4. Reserved quantity rises. See `BR-20`.
5. Every clocked-in picker on each affected team receives an Android push notification. See
   `BR-35` and `BR-53`.

### Flow 2: Picking

1. The picker **clocks in**. Until then, they see no orders at all. See `BR-70`.
2. Their profile shows their team and positions completed today, over 7 days, and this month.
   Below it sit two lists: **active orders** and **past orders**.
3. Orders filter to the picker's team by default, with a **read-only "all items" toggle**. Each
   card shows the order number, priority badge, **customer name**, driver or shop, the count of
   positions for that picker's team, a hint of how many belong to other departments, the time
   received, and progress against that team's share.
4. **Sort order: urgent first, then oldest first.** Orders arrive at the bottom, so the
   longest-waiting work stays near the top. See `BR-71`.
5. A position another picker holds stays **visible but locked**, labeled "Collecting by
   \<name\>". See `BR-01`.
6. Tapping an unclaimed position turns it **yellow** and locks it to that picker. **A picker
   can hold only one position at a time across the whole system.** A banner shows what they
   hold. See `BR-02`.
7. The picker walks to the item, collects it, and opens the scanner.
8. **Scanning is the only way to record quantity. The interface has no number field.** Each
   accepted scan adds its multiplier. Unit scans and pack scans mix freely. See `BR-03` and
   `BR-39`.
9. The scanner rejects two cases:
   - **Wrong product**: the screen flashes red and records nothing.
   - **Over quantity**: the scanner refuses and names the excess, for example, "This pack is 8
     more than the order requires." See `BR-40`.
10. **The camera counts one barcode once per presentation.** A short cooldown applies, or the
    code must leave the frame. Ten bottles require ten presentations. See `BR-72`.
11. When picked quantity reaches required quantity, the position turns **green**.
12. **The picker decides where to put the goods. The WMS does not model or record it.** The
    screen shows the customer name and driver so the picker can label them.
13. When **every position across every department** reaches complete, the order completes and
    the WMS queues an event for 1C. The order moves to past orders. See `BR-05` and `BR-48`.

**A person in 1C creates the realization document.** The WMS only signals that the order is
collected and ready. See `BR-73`.

### Flow 3: A manager assigns an order

A manager can assign a whole order to one picker, which locks those positions to that person.
**Department routing still applies**: an oils picker assigned a mixed order receives only the
oils positions. See `BR-13`. A manager can unassign or reassign at any point, including
mid-pick. See `BR-74`.

Shifts end at 18:00, and the team of 8 is small enough that nobody leaves a position held
overnight. Beyond the manager's force-release, the system needs no automatic release.

### Flow 4: The picker cannot find the item

1. The picker taps **Can't find item**.
2. **The WMS voids any scans already made on that position** and resets the picked count to
   zero. The picker returns anything already collected to the shelf, in its original place. See
   `BR-75`.
3. The position **leaves the available pool**. No other picker can claim it unless a manager
   assigns it by hand. See `BR-15`.
4. The picker becomes free immediately.
5. A discrepancy appears on the manager's **not-found** page showing who reported it, when, and
   from which order. The manager receives a push notification. See `BR-76`.
6. The manager adds a comment and forwards it. Forwarding **sends the discrepancy to 1C**, where
   the operator sees which order and which line has the problem, alongside the manager's
   comment. See `BR-16`. Only a forwarded discrepancy reaches 1C, so the manager still decides
   what the operator sees. See `BR-87`.
7. The operator corrects the order in 1C and saves. When the matching update arrives, the WMS
   **resolves the discrepancy automatically**, and any eligible picker can claim the corrected
   position. See `BR-17`.

### Flow 5: The shelf holds too few

An order needs 10 and the shelf holds 7. The picker taps **Not enough quantity**, records the
quantity found, and **takes nothing**. Partial picking is not permitted. See `BR-18`. The WMS
voids any scans already made, and the picker re-shelves those units. See `BR-75`. Everything
else follows flow 4.

### Flow 6: 1C changes an order

Each update carries the **full order**, which the WMS compares against its own copy, matching
lines **by product**. See `BR-60`.

| Change in 1C | Effect in the WMS |
|---|---|
| Line added, or quantity raised, on an active order | Work appears in the matching team queue. |
| Line added to a completed order | The order returns from past to **active** with the extra work appended. `5/5` becomes `5/9`. |
| Line deleted, or quantity reduced, nothing picked yet | The work disappears and the reservation falls. |
| Line deleted, or quantity reduced, work already picked | The WMS creates a **return-to-shelf** task for the affected quantity. |
| Order emptied entirely | The order disappears from the WMS. |
| Order emptied for one department only | It disappears from that team's view and stays visible to the other. See `BR-77`. |
| **Explicit deletion event** | Return-to-shelf tasks for everything already picked, then the order disappears. |
| Price or discount changed | The stored line snapshot updates. Reports already issued stay unchanged. |

### Flow 7: Returning goods to the shelf

**Any picker can take these tasks, regardless of team.** See `BR-19` and `BR-49`. The picker
returns the goods and marks the task done, with **no scan**. Tasks do not escalate on their
own; the manager watches for ones that linger and assigns someone. See `BR-78`.

### Flow 8: Combining distributor orders

Shop orders go straight to the customer and **never combine**. See `BR-09`. Distributor orders
wait for the truck.

- The WMS groups orders that share the **same customer**, the **same calendar day**, and the
  **distributor** channel. See `BR-10` and `BR-50`.
- The window closes at the end of the day.
- **Grouping affects display only.** Each 1C order keeps its own identity, its own reporting
  record, and its own completion signal. See `BR-11`.

**Example.** Customer A orders 5 positions at 09:00, and a picker completes all 5. The truck
leaves at 16:00. At 15:00 the same customer adds 4 more positions. The completed order reopens
and displays as **5/9**.

### Flow 9: A customer returns goods

The picker scans the returned item. **No reference to the original order is required.** See
`BR-25`. The scan identifies the product. Then one of two paths:

- **Good condition**: the picker shelves it, and the WMS sends an event to 1C. See `BR-26`.
- **Flawed**: the picker **photographs the damage where it is** and records a reason. The WMS
  creates a flawed-item record. The goods do not enter sellable stock. See `BR-27`, `BR-29` and
  `BR-97` — the photo is taken through the app and cannot be an existing picture.

**Some goods carry no barcode at all.** Accumulators arrive unlabelled, and the warehouse's own
codes (`BR-69`) are a plan rather than a fact for a customer standing at the counter with a
battery. Under the scanner there is a second way to say what the product is: the picker starts
typing its name and **chooses from the catalogue**. The record then carries the same product a
scan would have written, which is the point — a free-typed name is a row no report can add up
and nobody can trace. It works on both paths, good and flawed. See `BR-94`.

Replacements arrive from 1C as separate orders. **The WMS never creates orders.** See `BR-28`.

### Flow 10: A picker finds damaged goods on the shelf

This differs from a customer return. A picker finds a damaged unit in warehouse stock,
photographs it, and flags it. The WMS writes it off. See `BR-30` and `BR-56`. Naming a
barcodeless product works here too (`BR-94`) — damage does not check whether a label was
printed.

### Flow 11: Writing off flawed goods

Both sources land in one register on the manager's dashboard. Each entry shows the product,
source, picker, time, reason, and photo. The manager adds a **comment**, and the item is
**written off**: permanently out of sellable stock. See `BR-56`.

**No path exists to return goods to a vendor, repair them, or sell them at a discount.** The
register plus the manager's comment is the entire process.

The WMS queues a write-off event for 1C, where **a person posts the write-off document**. This
matches how realizations work. See `BR-73`. **Photos stay for 2 weeks from capture, then delete
automatically.** See `BR-79`.

**The other outcome is that the report was wrong.** Warehouse lighting and a scuff that looks
like a crack will produce those, so a manager can also mark an item **not flawed** — a
correction, not a disposal, so D-12 still holds and nothing leaves the warehouse. It needs the
same comment, because once the item leaves the register that comment is the only surviving
record of the decision.

**And then the unit has to get back on a shelf.** Reporting damage means the picker carried the
unit away from where it was, so clearing the register is only half the job: the WMS raises a
**return-to-shelf task**, which any picker can close without scanning. What 1C is told depends
on where the unit came from — a cleared customer return becomes stock 1C does not know it has,
a cleared shelf-found unit never left 1C's count. See `BR-93`.

### Flow 12: Shifts

Pickers clock in and out with a button. **Clocking in comes first**, because orders stay
invisible until then. See `BR-70`. A picker **cannot clock out while holding a yellow
position**. See `BR-04`.

---

## Status transitions

### Position

```
        ┌──────────► VACANT ◄──────────────────────────┐
        │              │ picker claims                 │
        │              ▼                               │
        │           PENDING  (yellow: visible to all,   │
        │                     locked, holder named)     │
        │          ╱    │    ╲                          │
        │  can't  ╱     │     ╲  not enough quantity    │
        │  find  ╱      │      ╲   (scans VOIDED,       │
        │       ▼       │       ▼   goods re-shelved)   │
        │  BLOCKED_NOT_FOUND   BLOCKED_SHORT            │
        │       │       │       │                       │
        │       └───────┼───────┘                       │
        │        1C order update resolves it ───────────┘
        │               │
        │               │ scanned quantity reaches required quantity
        │               ▼
        │           COMPLETED
        │               │ 1C removes or reduces this line
        │               ▼
        └────── RETURN_TO_SHELF ──► RETURNED
```

- A **manager force-release** moves `PENDING` back to `VACANT`.
- A `BLOCKED_*` position returns to `VACANT` only through a 1C order update, or a manual
  manager assignment.
- Positions never expire or release on their own. See `BR-06`.

### Order

```
RECEIVED ──► ACTIVE ──► COMPLETED ──► (past orders)
               ▲            │
               └────────────┘
      1C adds work to a completed order
```

**Completion reverses.** This is required behavior, not an edge case.

### Discrepancy

```
OPEN ──► FORWARDED (manager comment) ──► RESOLVED
                          ▲
              automatically, when the matching
              order update arrives from 1C
```

### Flawed item

```
                          ┌─► WRITTEN OFF (manager comment) ──► event queued
                          │                                     for 1C if the
RECORDED (reason + photo) ┤                                     source is a shelf
                          │                                     (BR-57)
                          └─► NOT FLAWED (manager comment) ───► return-to-shelf
                                                                task (BR-93)
```

**The two ends refuse each other**, and neither can be undone from the other. A
write-off has already told 1C; a clearance has already sent somebody to shelve
the unit.

---

## Business rules

IDs stay stable and never get reused. Rules group by topic, so the numbering runs out of
sequence.

### Picking and locking

| ID | Rule |
|---|---|
| **BR-01** | A claimed position stays **visible** to other pickers, shown as locked and labeled with the holder's name. Nobody else can claim it. |
| **BR-02** | A picker holds **at most one** pending position at a time, across all orders. |
| **BR-03** | Quantity rises **only through scanning**. No manual entry, no confirm-without-scan, and no supervisor override **except `BR-88`**, which closes a position at its full required quantity and never at a quantity anybody typed. A mismatched scan records nothing. |
| **BR-04** | A picker cannot clock out while holding a pending position. |
| **BR-05** | An order completes when all its positions complete, which queues an event for 1C. |
| **BR-06** | Positions never expire or release on their own. Only the picker or a manager force-release unlocks one. |
| **BR-39** | Unit scans and pack scans mix freely within one position. Each contributes its multiplier. **One product may have several barcodes for the same pack size**, because a reprint leaves old and new boxes on the shelf together for months and both have to scan. 1C holds both codes and the WMS reads both. |
| **BR-40** | A scan that would push picked quantity **above** required quantity gets rejected, with a message stating the excess. Over-picking never passes silently. |
| **BR-48** | Order completion requires **all positions across all departments**. A picker's progress counter shows only their team's share. |
| **BR-55** | The **all items** toggle is **read-only**. A picker can view other departments but never claim there. |
| **BR-71** | Order list sort: **urgent first, then oldest first.** Newest at the bottom. |
| **BR-72** | The scanner counts one barcode once per physical presentation. Ten units require ten presentations. |
| **BR-75** | Reporting *can't find* or *not enough quantity* on a **partly scanned** position **voids all its scans**, resets picked quantity to zero, and requires the picker to re-shelve anything already collected. |

### Orders

| ID | Rule |
|---|---|
| **BR-07** | Channel detection: a **driver name means distributor**; a sales agent containing `მაღაზია` with no driver means **shop**. Shop numbering is typed freely and carries no meaning. |
| **BR-08** | Priority (`normal`, `high`, `urgent`) comes from the manager, not from 1C. Default `normal`. |
| **BR-09** | Shop orders never join a group. |
| **BR-10** | Distributor orders group by customer and day. |
| **BR-11** | Grouping affects display only. Each 1C order keeps its identity, reporting record, and completion signal. |
| **BR-45** | One **product** — brand and article together (`BR-90`) — appears **at most once per order**. A payload naming the same pair twice gets **rejected and raised to the manager**, never guessed at. **The same article under two different brands is two products and passes**, which is the ordinary case the old article-only reading refused: an order carrying JAPKO `1234` and FEBI `1234` is legitimate and would not have loaded at all. |
| **BR-50** | "Same day" means the calendar day in Tbilisi. |
| **BR-28** | The WMS **never creates orders**. Replacements arrive from 1C as separate orders. |
| **BR-68** | The 1C document number **resets each year** and cannot serve as a key alone. The order key is **(year, document number)**, or 1C's GUID where one exists. |
| **BR-74** | A manager can unassign or reassign an order at any point, including mid-pick. **Reassignment takes back what it reserves**: a position held by anybody but the new assignee, inside that assignee's reach, is released and its holder told — two people cannot both believe an item is theirs. Nothing is voided, exactly as a force-release voids nothing (`BR-06`): the units are off the shelf and staying with the order, and the count carries over to whoever picks it up. Unassigning releases nobody — reopening an order to everyone is no reason to interrupt the person already picking it. |
| **BR-77** | An order emptied for one department disappears from that team's view and stays visible to the other. Emptied entirely, it disappears. |
| **BR-73** | The WMS only **signals** that an order is collected, or that stock moved. **A person in 1C posts the realization and write-off documents.** The WMS never creates 1C documents. |

### Departments and teams

| ID | Rule |
|---|---|
| **BR-12** | Positions route by **article department**, with three values: `ზეთები` to the oils team, `ნაწილები` to the parts team, `ორივე` to **both**. The table is data-driven, not hard-coded. |
| **BR-13** | Manager assignment never overrides department routing, and **reserves only what the assignee can actually pick** — their own team's positions plus `ორივე`. Everything else stays with the team it routes to, because an oils picker handed a mixed order cannot pick its parts lines and locking them would leave the order permanently unfinishable (`BR-48`). Within that reach the order is **theirs alone**: it leaves every other picker's list entirely rather than appearing as work they may look at and not take. It stays visible in the read-only all-items view (`BR-55`), where nothing is claimable anyway. An assignment that would reserve **nothing** — an oils-only order given to a parts picker — is **refused**, because it reads on every screen as work allocated to somebody who will never see it. |
| **BR-14** | A picker belongs to exactly one team. |
| **BR-36** | An unmapped article defaults to `ნაწილები` and appears on the manager's review list. |
| **BR-49** | Returns, damage reports, and return-to-shelf tasks are open to **any picker regardless of team**. |

### Data the WMS owns

| ID | Rule |
|---|---|
| **BR-37** | **1C holds the barcodes**, several per product where needed, each with a multiplier. The WMS reads them for the products on an order once it arrives, and looks up a code it has never seen the first time it is scanned. It keeps a copy to scan against and never edits it. |
| **BR-46** | The department mapping is **the WMS's own record**, not a copy. It needs backups and export. The barcodes are 1C's (`BR-37`): **1C decides which product a barcode belongs to**, and nothing is deleted from the WMS's copy for being absent from one answer, because a reprinted box leaves two codes on the shelf for months and both must scan. |
| **BR-58** | **Every quantity sent to 1C is in individual sellable units.** The WMS expands pack multipliers before an event leaves. 1C never learns that a box was involved. |
| **BR-59** | 1C supplies **article, name, price and barcodes**, and **no brand field** on order lines today. Barcodes come through their own two calls (`BR-37`), never inside product or order messages. The brand is read out of the name by the WMS (`BR-91`). If 1C sends a discrete brand, it is preferred over the parsed one and nothing else changes. |
| **BR-60** | Order lines join to the catalog **by brand and article together** (`BR-90`). Matching by product name is **forbidden**: names are free text in two scripts, and one typo makes a position impossible to pick. Reading the brand out of the name (`BR-91`) is not that — it takes one short segment, compares it against a known list, and only when the article is ambiguous. |
| **BR-90** | **A product is a brand and an article together.** The article alone is not unique: two manufacturers routinely stamp the same part number on different parts, and JAPKO `1234` and FEBI `1234` are two genuinely different brake pads. Brand plus part number is how the auto-parts trade identifies a part everywhere, and the WMS follows it. Keyed on the article alone the two collapse into **one record**: both sets of barcodes attach to it, and a scan of either box satisfies an order line naming either — `BR-03`'s guarantee gone silently, with a green tick. The pair is the join key for order lines (`BR-60`), the barcode catalog (`BR-37`), the department mapping (`BR-12`) and internal labels (`BR-69`). |
| **BR-91** | **The brand is the first segment of the product name**, before the first ` - `, upper-cased and trimmed. 1C sends no brand field (`BR-59`) and there is nowhere else to get it. **Only the first segment is read.** A name may carry further manufacturers further along — `JAPKO - ფილტრი ჰაერის - HYUNDAI SONATA 2014+ KIA OPTIMA 2015+ 2.4` names three and belongs to the first — so searching the whole string finds all of them and settles nothing. **A stated brand always decides**, whether or not the article is shared: the line named a manufacturer and there is nothing to weigh. A pair nobody holds yet is simply a **new product** — two brands sharing a part number means a third can — and it lands on the review list with no barcodes, where `BR-61` stops it being picked until somebody catalogues it. **A name with no brand in it** is the only open question, and the article answers it: carried by **one** product, that one, and the name is never read at all — the overwhelming majority of lines, and why a badly formatted name cannot break an ordinary order; carried by **none**, a new product whose maker is unstated; carried by **two or more**, unanswerable, so it is recorded under no brand, which carries no barcodes, and `BR-61` blocks the position while `BR-89` is how a manager says which product it is. **Never guessed at** — a wrong guess here is a picker scanning the wrong goods and being believed, which is the one outcome this system exists to prevent. |
| **BR-61** | A position whose **product** has **no barcode** cannot be picked, because `BR-03` forbids completion without a scan. The WMS blocks it and raises it to the manager as a catalog gap **when the order arrives**, not when a picker reaches the shelf. A line the WMS cannot resolve to exactly one product (`BR-91`) blocks the same way and for the same reason. |
| **BR-69** | Products without a manufacturer barcode receive an internal code **`WMS-<brand>-<article>-<pack size>`** — the brand is in the code because the article alone does not identify a product (`BR-90`), and two manufacturers sharing an article would otherwise be issued the same label — one per pack size, so a product bought loose and by the case can carry a label for each, and the label itself states what one scan counts — printed as **QR — or Code128**, never a fabricated EAN-13, which could collide with a real allocated code. **QR is the one to print.** The code contains letters and a hyphen, so EAN-13 cannot hold it at all; Code128 can, but it is a 1D symbol and a phone camera needs it sharp, level and well lit — the conditions a warehouse aisle is worst at. A QR code reads at an angle, in poor light, and when part of the label is scuffed. **The picker app's scanner must have these formats enabled**: configured for EAN-13 alone, as a scanner for a retail catalogue naturally would be, it will never read a single one of these labels. |
| **BR-80** | One barcode never maps to two **products**. 1C is the master: if it names another product for a code the WMS holds, its answer replaces the stored one. |

### Integration

| ID | Rule |
|---|---|
| **BR-62** | 1C posts webhooks to the WMS. **The WMS sends its events to one 1C endpoint**, at most 100 per request, oldest first; whatever 1C does not accept is sent again from the same place, in the same order, with a growing wait, until it is. 1C polls nothing. |
| **BR-63** | Order deletion arrives as an **explicit event**. Absence of a message never implies deletion. |
| **BR-64** | Every message carries an **idempotency key**, so replays cause no harm. |
| **BR-65** | A **reconciliation endpoint** lets either side re-request an order's state and compare open orders. |
| **BR-66** | HTTPS plus a shared secret that signs each request body. UTF-8 throughout, and timestamps carry a time zone. |
| **BR-81** | Order updates carry the **full order**, not a delta. |
| **BR-92** | **1C registers the same product twice**, by accident, when goods arrive and somebody enters them at receiving: one product, two 1C codes, both live, both carrying stock. Because the WMS keys on brand and article (`BR-90`) and never on 1C's code, both registrations resolve to **one product record** — one set of barcodes, one department, one position on one order. Nothing is asked of a manager and the warehouse never learns it happened. **The WMS hides this duplication; it does not fix it**, and two consequences stay with 1C. The live stock figure for that product is **split across two records**, so `BR-82` can report part of it and read as a shortage that is not there. And the operator posting the realization has two records to choose between. the client's developers must be told both, because neither is visible from this side. |

### Discrepancies

| ID | Rule |
|---|---|
| **BR-15** | After *item not found*, the position **leaves the available pool**. Only a manual manager assignment returns it to a picker before the discrepancy resolves. |
| **BR-16** | *Forward to operator* **sends the discrepancy to 1C** as an outbound event, so the operator sees which line has a problem and what to change or delete. The event carries the order, the article, the discrepancy type, the quantity required and found, the reporting picker, and the manager's comment. A comment is mandatory. |
| **BR-87** | The manager is a filter, not a relay. A discrepancy reaches 1C **only when a manager forwards it**, never when a picker first reports it. Forwarding again after editing the comment emits a further event, numbered in sequence. |
| **BR-17** | A discrepancy resolves **automatically** when the matching order update arrives from 1C. A manager never closes one by hand. |
| **BR-18** | On insufficient quantity the picker **takes nothing** and records the quantity found. Partial picking is not permitted. |
| **BR-19** | Return-to-shelf tasks need **no scan** and restore the quantity to available stock on completion. |
| **BR-89** | 1C **renumbers products**, roughly every three to six months, and the warehouse keeps boxes under the old number long afterwards. The brand does not change, so a renumbering changes the article and with it the product key (`BR-90`): the product arrives as a stranger — unreviewed, with no barcodes — while its codes stay on a number nobody orders, and a picker holding the right goods is told they have the wrong product. A manager may record that two products are **one product**; a box scanning as either then satisfies an order line naming either, in both directions, and the superseded one leaves the review and no-barcode queues. **This does not weaken `BR-03`**: the two are one product, recorded as such by a manager and audited, because linking two genuinely different products would let a picker scan the wrong thing and be believed. Cycles are refused, and the link can be undone. **This is not the accidental double registration**, which is `BR-92` and needs nobody at all, because there the key does not change. |
| **BR-88** | A **manager** may close a position that cannot be scanned, at its **full required quantity**, with a mandatory reason. It is the answer to one situation and no other: the goods are at the shelf, they are the right goods in the right quantity, and the code will not read — a damaged label, a product the warehouse has never barcoded. A picker who cannot find the product reports *not found* (`BR-15`) and one who finds too few reports a shortage (`BR-18`); **neither needs a scan**, so neither belongs here. **No quantity is accepted from anybody**, which is what leaves `BR-03` intact: a manager authorises, they do not count. Each one records who, when and why, shows on the position, notifies the picker, and is **counted on the dashboard for the day** — a figure that should stay near zero, because a run of them means the scanner, the labels or the catalog is failing and the warehouse is working around it one phone call at a time. |

### Stock

| ID | Rule |
|---|---|
| **BR-20** | An arriving order raises the reserved quantity. |
| **BR-22** | `Available = Total (live from 1C) − Reserved (WMS)`. |
| **BR-24** | **1C is the source of truth for stock.** |
| **BR-82** | **The WMS holds no stock ledger.** It tracks **reservations only**. Total quantity comes **live from 1C, per product, on demand** when someone opens the stock library. No bulk copy exists, so nothing drifts. |
| **BR-83** | A reservation releases when the WMS signals order completion to 1C. |

### Returns and damaged goods

| ID | Rule |
|---|---|
| **BR-25** | A return scan needs no original order reference. |
| **BR-26** | A good-condition return goes back on the shelf and produces an event for 1C. |
| **BR-27** | A flawed customer return never enters sellable stock. |
| **BR-29** | Every flawed record requires a **defect reason and a photo**. |
| **BR-97** | The photo is **taken in the app, at the time**. There is no way to attach an existing picture, because a damage report carrying a photograph of something else is a write-off nobody can check. It is not proof — a determined person can photograph a screen — but the easy route, two taps in a gallery, is closed. What it costs is that a damage report cannot be filed from a device with no camera. |
| **BR-30** | A flawed unit **found on the shelf** reduces stock. A flawed **customer return** does not, because it left stock when it sold. |
| **BR-56** | A flawed item gets **written off**: permanently out of sellable stock, retained in the register with the manager's comment. No vendor-return, repair, or discount-resale path exists. |
| **BR-57** | A **shelf-found** write-off produces an event for 1C so its ledger stays correct. A **customer-return** flawed item does not. Because the WMS holds no stock ledger, this keeps **1C's** number right, not the WMS's. |
| **BR-79** | Photos stay for **2 weeks from capture**, then delete automatically. |
| **BR-94** | Goods that carry **no barcode** are taken back by **naming the product from the catalogue** — never by typing a free name. `BR-61` still refuses to let such a product be *picked*: picking promises the box in the hand is the box on the order, and only a scan keeps that promise. Taking one back promises nothing about goods going out, so refusing there only loses the record. |
| **BR-93** | A report a manager clears as **not flawed** produces a **return-to-shelf task**. Reporting damage means the picker picked the unit up, so clearing the register alone leaves sellable goods standing in the damaged-goods area. A cleared **customer return** credits 1C's stock once it is shelved, exactly as `BR-26` does; a cleared **shelf-found** unit credits nothing, because `BR-57`'s deduction happens on write-off and this one was never written off. |

### Prices

| ID | Rule |
|---|---|
| **BR-41** | The order comment is **displayed, never parsed**. It can carry the real agreed price, but no logic depends on it. |
| **BR-42** | Prices, discounts, and net amounts are **copied onto the line when the order arrives**. A later price change in 1C never alters a report already issued. |
| **BR-43** | Reported revenue is **post-discount and VAT-inclusive**, with VAT shown separately, matching the 1C printout. |
| **BR-44** | 1C supplies **gross unit price, discount, and net line amount as three separate fields**. |

### Display

| ID | Rule |
|---|---|
| **BR-38** | Pickers see **customer names**, never codes, because they write the name on the goods. Distributor orders show the driver; shop orders show a shop marker. |
| **BR-47** | Pickers see their team's positions by default, with a count of other-department items and a read-only all-items toggle. |
| **BR-84** | Scan feedback is **visual only: red and green. No sound.** |

### People, access, and audit

| ID | Rule |
|---|---|
| **BR-31** | Every status change records **who and when**. The audit trail only appends, and it is retained indefinitely. |
| **BR-32** | A manager **cannot edit or reverse a completed scan**. Corrections belong in 1C. |
| **BR-33** | Only managers see prices and revenue. A picker's stock library shows quantities only. |
| **BR-34** | Pickers see their own KPI. Managers see everyone's. |
| **BR-51** | The KPI counter counts **positions completed, not units**. A 10-unit position scores 1. |
| **BR-54** | A picker signs in on **one device at a time**. |
| **BR-67** | Two roles exist: picker and manager. **No administrator tier.** the client has more than one manager. |
| **BR-70** | **Clocking in gates everything.** A picker sees no orders until clocked in. |
| **BR-85** | Password reset is **self-service**: a person changes their own, and proves it is them by typing the current one. |
| **BR-96** | **The picker's phone stays signed in**, and the period renews every day the app is used — so somebody working normally signs in once and not again. It runs out only for a device nobody has opened in three months. Nothing else is weakened: signing out, signing in elsewhere (`BR-54`), deactivation (`BR-86`) and a password reset (`BR-95`) all end it at once. The manager's browser is unchanged. |
| **BR-95** | Somebody who has **forgotten** their password cannot use `BR-85`, and there is no email or phone number to send anything to. A **manager issues a temporary password** and reads it out; it must be replaced at the next sign-in, and issuing it signs every device that account was using out. A manager cannot reset their own — the client's two managers reset each other. If **both** are locked out, the last resort is a command on the server, which needs an access no attacker on the warehouse network has. |
| **BR-86** | Accounts get **deactivated, never deleted**, so the audit trail can always resolve a name. |

### Notifications

| ID | Rule |
|---|---|
| **BR-35** | Any order event pushes a notification to **all pickers on each affected team**. |
| **BR-53** | Notifications reach **clocked-in pickers only**. |
| **BR-76** | **Managers receive push notifications** for discrepancies and flawed items. |

---

## Stock

The WMS keeps **no stock ledger**.

| Quantity | Owner | How it works |
|---|---|---|
| **Total stock** | 1C | Fetched **live, per product, on demand** when someone opens the stock library. Never copied, never bulk-synchronized. |
| **Reserved** | WMS | Computed from active orders: everything on an order the WMS has not yet signaled as complete. |
| **Available** | Derived | `Total − Reserved`, at query time. |

Stock movements reach 1C as **events**: order collected, good return, write-off. A person in
1C posts the matching document. See `BR-73`.

**Why this beats copying stock into the WMS.** An earlier design cached the total and adjusted
it locally. That produced three problems: drift between the two systems, a sync-failure alarm
to build and watch, and a defect where a locally recorded write-off would reverse at the next
sync. Querying on demand removes all three. The cost is that the stock library needs 1C
reachable, which is acceptable because nothing on the picking path depends on it.

**One known imprecision.** A reservation releases when the WMS signals completion, but 1C's
total drops only when a person posts the realization. During that gap, available quantity
reads slightly high. It corrects itself, and the effect is small at this volume.

**Open question.** Whether 1C's stock figure counts physical units or already excludes 1C's own
reservations. If the second, subtracting the WMS reservation would count it twice. See
[Q-2](#open-questions).

---

## Reports

A manager runs one report over a chosen date range:

- Completed orders
- Total items sold
- **Revenue by distributor channel**, post-discount and VAT-inclusive, with VAT shown separately
- Line-by-line movement audit: **quantity sent**, **quantity returned good**, **quantity
  flawed**

Output: a print layout, plus spreadsheet and PDF export. Managers only. See `BR-33`.

### Picker KPI

Positions completed **today, over 7 days, and this month**, shown on the picker's own profile
and on the manager's view of everyone, alongside who is clocked in and what they hold.

> **Two limits worth stating plainly.**
>
> Because `BR-03` makes a wrong pick impossible, **mis-picks cannot be measured here**. The rate
> reads zero by construction. The signals that carry real information are **discrepancy
> frequency**, **time per position**, and **force-release frequency**.
>
> Because every bottle of a product carries the **same** barcode, scanning one bottle seven
> times produces exactly the same data as scanning seven bottles. `BR-72` blocks accidental
> double reads. It cannot block deliberate ones. **The count depends on the picker's honesty.**
> This is a known limit of barcode verification: the system guarantees the *right product*, not
> the *counted quantity*.

---

## Screens

### Picker: Android phone

| Screen | Contents |
|---|---|
| Sign in and clock in | Username and password, self-service reset, **clock-in required before anything else** |
| Profile | Name, team, positions today, 7 days, month. **Lock banner** when holding a position, with a direct scan action |
| Orders | Team filter plus read-only all-items toggle, active and past tabs, search by order number, article, or item name. Sorted urgent first, then oldest first |
| Order card | Order number, priority badge, **customer name**, driver or shop, team position count, other-department hint, time received, progress |
| Position list | Item name, brand, article, department, driver or channel, required quantity, status, action |
| Collection panel | Three tabs: **collect and scan**, **can't find item**, **not enough quantity**. Product, article, driver, required quantity, running count, lock notice |
| Scanner | Camera view, **green accept, red reject**, no sound, an over-quantity message that names the excess, and a same-code cooldown |
| Return and damage scan | Scan to identify, then choose good or flawed. Flawed requires **photo and reason**. Goods with no barcode are named from the catalogue instead (`BR-94`) |
| Return-to-shelf tasks | Open list, any picker, mark done |
| Stock library | Search by name, brand, or article. Total, reserved, available. **No prices** |
| Clock out | Blocked while holding a position, with an explanation |

### Manager: desktop browser

| Screen | Contents |
|---|---|
| Dashboard | Who is clocked in, what each holds, order progress |
| Orders | All active and past. Assign, unassign, reassign, set priority, force-release |
| Pickers | Create, edit, **deactivate**. Team assignment, per-person KPI |
| Not-found queue | Who, when, which order. Comment, forward, resolution state |
| Insufficient-quantity queue | **A separate page**, plus quantity found |
| Flawed items register | Both sources. Reason, **photo**, reporter, manager comment, write-off |
| Product catalog | Brand, article, department mapping, **unreviewed products**, **products with no barcode**, **articles shared by two brands** |
| Barcodes | No screen of their own: each product's codes are shown read-only on the products screen |
| Reports | Date range, print, spreadsheet, PDF |

---

## Decisions

These 17 questions are settled and were argued through. **Reopen one only with new
information.**

| ID | Decision | Reasoning |
|---|---|---|
| **D-1** | **No operator interface, no administrator tier.** | The operator already has 1C, and forwarded discrepancies arrive there (`BR-16`), so the operator never needs to leave it. Duplicating order editing would create a second source of truth. |
| **D-2** | **Pick per order, not from an aggregated sheet.** | The aggregated sheet is efficient at the shelf but needs an **unverified human split** afterward, which is where wrong deliveries start. The cost is more walking. Grouping the queue by driver, then article, reduces it. |
| **D-3** | **Require a network connection. No offline picking.** | Only the server can enforce one-picker-per-position. Two offline phones would both claim the same position. |
| **D-4** | **Group orders for display, never merge the records.** | Fusing two 1C orders breaks the correspondence of IDs, which makes every later update ambiguous. |
| **D-5** | **1C keeps the ledger. The WMS keeps reservations.** | Two systems counting the same goods will diverge. Not counting at all beats counting carefully. |
| **D-6** | **No manual quantity entry. Reject over-scans.** | Manual entry restores the exact gap this project exists to close. |
| **D-7** | **Report revenue post-discount and VAT-inclusive.** | The figures must match the 1C printout, or managers stop trusting the app. |
| **D-8** | **Display the order comment, never parse it.** | It carries hand-agreed prices in free text, such as `/ფასი 750/`. Parsing would be fragile and silently wrong. |
| **D-9** | **Treat the prototype as a picture, not a specification.** | Its scan logic completes a whole position on one scan. See [Appendix C](#appendix-c-the-ai-studio-prototype). |
| **D-10** | **Defer shelf locations, but leave room for them.** | The client has not addressed the warehouse yet. |
| **D-11** | **Managers cannot reverse a completed scan.** | If the scan matched, the pick was correct. Corrections belong in 1C. |
| **D-12** | **Write off flawed items, with no other outcome.** | No vendor return, repair, or discount resale. The register plus a manager comment is the whole process. |
| **D-13** | **Host in the cloud, and have the WMS send its events to 1C.** | The cloud gives automatic backups and no server for a non-technical manager to maintain. Revised 2 October 2026: the WMS delivers to one 1C endpoint and owns the retries and ordering, so 1C builds no polling loop. Events wait in the WMS while 1C is unreachable. |
| **D-14** | **Join on brand and article, never on product name.** | The article alone is not unique — two manufacturers stamp the same part number on different parts (`BR-90`). Names stay forbidden as a key: free text, mixed scripts, bracketed suffixes, and one typo makes a position impossible to pick. |
| **D-15** | **Use three department values, not four categories.** | Barrels are oils. Tires are "both". The extra layer added nothing and made the spreadsheet harder to fill in. |
| **D-16** | **Print internal barcodes as `WMS-<brand>-<article>-<pack>` in Code128 or QR.** | A fabricated EAN-13 can collide with a real allocated code. The brand is in the label because two brands sharing an article would otherwise be issued the same one. |
| **D-17** | **Run paper alongside the app for the first week, on one team.** | If the app has a bad morning in week one, eight idle pickers with no fallback is an unacceptable outcome. |
| **D-18** | **Read the brand out of the name, rather than wait for 1C to send one.** | 1C's document carries article, name, quantity and unit, and no brand column — the sampled order confirms it. Waiting on a 1C change would put the largest remaining risk on somebody else's calendar, and the name already carries the brand in a convention its operators keep. Safety comes from **scope, not from the parsing**: the brand is read only where an article is ambiguous, matched against a known list, and an unclear answer blocks rather than guesses (`BR-91`). A discrete brand field from 1C is still worth asking for and slots straight in, but nothing waits for it. |

---

## Risks

| ID | Risk | Response |
|---|---|---|
| **R-1** | **The 1C integration sits on the critical path and a third party writes it**: the client's own 1C developers. | Put every 1C call behind **one adapter with a fake implementation**, so the whole WMS can be built and demonstrated before the contract exists. Agree the contract in writing early. |
| **R-2** | **No test 1C instance exists.** Integration testing would otherwise run against live orders. | The client creates one once the backend and frontend are ready. Track it, because this must not slip to launch week. |
| **R-6** | **1C's barcode records are a single point of failure.** The verification guarantee rests on them being right. | A product with no barcode is blocked and raised to a manager when 1C answers; a code 1C does not know is refused at the scan. Corrections are made in 1C. |
| **R-10** | **A product with no barcode blocks any position that uses it.** See `BR-61`. | Surface catalog gaps to the manager **when the order arrives**, plus a standing list of products with no barcode. |
| **R-11** | ~~The pre-launch barcode walk-through.~~ **Retired 2 October 2026**: 1C holds the barcodes. What remains is a spot check — scan a sample of real boxes against 1C's codes before launch. | — |
| **R-4** | **Picking per order means more walking than the aggregated sheet.** | Accepted deliberately. See D-2. Watch it during the pilot, because this is the most likely reason the floor rejects the system. |
| **R-5** | **`BR-02` limits throughput** by allowing one position at a time. | Accepted deliberately, for unambiguous accountability. This is the first rule to revisit if volume grows. |
| **R-12** | **Counted quantity depends on picker honesty.** Barcodes identify products, not individual units, so seven scans of one bottle look identical to seven bottles. | Accepted. `BR-72` blocks accidental double reads. Monitor per-picker timing: implausibly fast positions are the detectable signal. |
| **R-13** | **The brand comes out of a naming convention, not a field.** Six of six sampled documents put it in the first segment, but a convention is kept by people and can lapse. | Contained by design, not by hope: the brand is read **only where an article carries more than one product**, and an unclear answer **blocks and asks a manager** (`BR-91`). A lapse costs one question, not a wrong pick. Count the ambiguous articles from 1C's catalogue (`/catalog`) — that number is the real size of this risk, and today nobody knows it. |
| **R-14** | **1C's stock figure is split when a product was registered twice** (`BR-92`), so the stock library can show part of the truth and read as a shortage that is not there. | Not fixable from this side. Tell the client's developers, and ask whether their stock endpoint can answer per brand and article rather than per 1C record. |
| **R-8** | **The WMS does not model where picked goods sit.** | Out of scope. Warehouse convention covers it. This will matter as volume grows. |

---

## Open questions

Seven remain. **None of them block database design.**

| # | Question | Owner | Timing |
|---|---|---|---|
| **Q-1** | Does the 1C payload carry the **article** on every line, and can 1C expose a **GUID** per order? | 1C developers | Next week |
| **Q-6** | Where should a forwarded discrepancy appear **inside 1C** (`BR-16`)? A note on the order, a task for the operator, or a separate list? The WMS sends the same event either way, but the operator has to notice it. | 1C developers | Next week |
| **Q-2** | Does 1C's stock figure count **physical units**, or does it already exclude 1C's own reservations? If the second, subtracting the WMS reservation counts it twice. | 1C developers | Next week |
| **Q-3** | How many **orders per day**, roughly? | The client | — |
| **Q-4** | How many **products**, roughly, and how many **articles are shared by two brands**? The second is the true size of R-13. | The client | — |
| **Q-7** | Does 1C hold the **brand as a discrete attribute** (`Производитель`, `Бренд`, or similar), or only inside the product name? If discrete, sending it removes the parsing in `BR-91` entirely. **Nothing waits on the answer** — see D-18 — but a yes is strictly better. | 1C developers | Next week |
| **Q-5** | What is the scope of **phase one**, and the monthly hosting budget? | The client | — |

### Settled

Barcode ownership · unit translation · integration transport · order key · explicit deletion ·
duplicate-scan handling · internal barcode format · spreadsheet format · department values ·
product identity (brand and article) · where the brand comes from ·
voiding partial scans · positions held overnight · stock model · write-off signaling · product
master sync · authentication · sort order · clock-in gating · sound · photo retention ·
password reset · deactivation · manager push notifications · unassign and reassign ·
zero-position orders · parallel running at launch · who builds the 1C side · hosting · backups ·
audit retention.

---

## Out of scope

Listed so nobody assumes otherwise:

- **Inbound receiving and put-away.** Supplier deliveries stay a 1C and paper process.
- **Shelf locations.** See D-10. The data model must leave room to add them later.
- **Where picked goods go.** The picker decides. The WMS neither directs nor records it.
- **Stocktaking and cycle counting.**
- **Packing, labeling, loading, and dispatch.** Loading gets confirmed in 1C.
- **Invoices, realizations, and write-off documents.** The WMS signals; a person in 1C posts.
  See `BR-73`.
- **An operator interface and any administrator tier.** See D-1.
- **Barcode label printing.** the client prints internal codes and records them in 1C.
- **Replenishment and transfers between locations.**
- **The 1C side of the integration.** the client's developers own it.

---

## Appendix A: Traceability to the pitch deck

| Deck claim | Where it lands |
|---|---|
| Scan before complete | `BR-03`, flow 2 |
| An order cannot close without full scanning | `BR-03`, `BR-05` |
| One-button shortage alert | Flows 4 and 5 |
| Live manager dashboard | [Reports](#reports), [Screens](#screens) |
| Returns as two buttons | Flow 9 |
| Status, time, and author on every unit | `BR-31` |
| 1C stays unchanged | [System boundary](#system-boundary) |
| Only verified data reaches 1C | `BR-05`, `BR-26` |
| Phased rollout, camera scanning first | D-17 |

## Appendix B: Source documents

| Document | What it established |
|---|---|
| **10001**, 18 Aug 2026 | Shop order shape, `მაღაზია1` in the agent field, line and VAT structure |
| **10002**, 18 Aug 2026 | Distributor order, **mixed oils and parts**, **discount columns** (410.00 → −60.00 → 350.00) |
| **10003**, 11 Aug 2026 | **A hand-agreed price in the comment**: 870.00 printed, 750.00 charged, `/ფასი 750/` |
| **10004**, 11 Aug 2026 | Driver written by hand across the sheet ("გაგა"), and a 200ლ barrel line |
| **10005**, 11 Aug 2026 | Company customer (`შპს ვოლტი`), **batteries** alongside oils and filters, 11 lines |
| **`ლაშა - ზეთები - 11.08.2026`** | The hand-built per-driver, per-department consolidation sheet: articles as rows, customers as columns, totals (6 + 2 + 23 + 56 = 87), pen ticks. **The artifact this system replaces.** |

## Appendix C: The AI Studio prototype

React and Vite, with all state in one
`WarehouseContext`. Reviewed at source level.

### Its type model

| Type | Shape |
|---|---|
| `Role` | `'picker' \| 'manager' \| 'operator'` |
| `Department` | `'Car Oils' \| 'Car Parts'` |
| `ItemStatus` | `'unclaimed' \| 'pending' \| 'completed' \| 'not_found' \| 'insufficient_qty'` |
| `WorkerUser` | id, name, email, avatar, team, role, `status`, `currentCollectingPositionId?`, `stats {today, week, month}` |
| `OrderItem` | id, orderId, orderNumber, itemName, category, quantityRequired, quantityPicked, sku, **qrCode (a single string)**, distributor, `binLocation?`, unitPrice, status, collectingWorkerId and Name, collectedAt, reportedAt, notes, `isReplacement?`, `flawedItemToReturn?` |
| `Order` | id, orderNumber, customerName, createdAt, status, priority, items, `isConsolidated?`, `lastModifiedByOperatorAt?`, `assignedPickerId`, Name, At |
| `DiscrepancyReport` | type, positionId, order refs, picker, timestamp, qtyRequired, qtyFound, resolved, `sentToOperator?`, `operatorResolved?`, `operatorNotes?` |
| `FlawedItem` | item refs, category, customerName, distributor, picker, scannedAt, reason, `status`, `replacementOrderId?` |
| `ItemToPutBack` | order refs, item, quantity, `status`, returnedBy, returnedAt |
| `ReturnedItemRecord` | item refs, category, distributor, picker, scannedAt, customerName?, notes? |
| `StockItem` | itemName, sku, qrCode, category, distributor, totalStock, reservedStock, unitPrice |
| `SystemNotification` | title, message, timestamp, type, read, orderId? |

### What it gets right

- **It enforces the one-position lock.** `startCollectingPosition` refuses when
  `currentCollectingPositionId` already holds a value, which matches `BR-02` exactly.
- **Order-level assignment** locks other pickers out.
- Orders complete automatically when every item reaches `completed`, matching `BR-05`.
- The interaction design throughout: order cards, locked-and-named states, the three-tab
  collection panel, and the persistent lock banner.

### Where it diverges: do not copy these

1. **One scan completes an entire position.** `completePositionWithQR` compares one scanned
   string to `item.qrCode` and, on a match, sets `quantityPicked = quantityRequired`. One scan
   satisfies a 10-unit position. This is the exact gap the project exists to close, and it
   contradicts `BR-03`, `BR-39`, and `BR-40`.
2. **No barcode catalog.** `qrCode` holds one string per line, so pack barcodes and multipliers
   have nowhere to live. [Barcodes](#barcodes) is entirely additional work.
3. **Two departments only**, stored on the item rather than resolved through a mapping.
4. **No discount, VAT, comment field, or clock in and out.**
5. **The `operator` role still exists.** Out of scope per D-1, although the discrepancy *fields*
   model the forwarded-and-resolved lifecycle of `BR-16` and `BR-17` usefully.
6. **`FlawedItem.status`** offers `replacement_created` and `dismissed`. `BR-56` supersedes both.
7. **It keeps a local stock ledger** in `totalStock`. `BR-82` supersedes it.
8. **`binLocation?`** exists but goes unused, which matches D-10.

### Verdict

Take the **interaction design and the naming**. Rebuild the **rules** from
[Business rules](#business-rules). The prototype is a picture of the product, not a
specification of it.
