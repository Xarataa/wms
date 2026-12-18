# WMS — Frontend Specification
## ტექნიკური დავალება: Picker & Manager Applications

**Revision 3** — 2026-08-25
**Derives from:** [`01-business-process.md`](01-business-process.md) Rev 7 ·
[`02-technical-specification.md`](02-technical-specification.md) ·
[`04-api-specification.md`](04-api-specification.md)

Two applications, one shared layer. The picker app is **phone-first**; the manager app is
**desktop-first**. They are separate builds because their layouts, input methods and priorities
have nothing in common — one is used with one hand while walking, the other with a mouse at a
desk.

---

## 1. Shared layer — `Frontend/shared/`

```
shared/
├── api/            typed client, one function per endpoint; error-code mapping
├── types/          generated from the backend OpenAPI schema, never hand-written
├── i18n/           ka.json (default), en.json, useT()
├── lib/            money (decimal strings), time (Asia/Tbilisi), formatting
└── ui/             Button, Badge, Modal, Toast, Spinner, EmptyState
```

- **Types are generated from the backend OpenAPI schema.** `drf-spectacular` emits the
  schema, `openapi-typescript` converts it, and the result is committed. CI fails when
  regenerating produces a diff. A field renamed on the server must break the frontend build,
  not fail silently at runtime.
- **Money never becomes a float.** The server sends quoted decimal strings (`"150.0000"`) —
  decided 22 August 2026, replacing Revision 1's E4 integers. Parse with a decimal library at
  the render boundary. **`parseFloat` is a bug**, and a silent one: it looks correct on every
  price you happen to test and turns 150.00 into 149.99999999 on one you do not.
- **Times render in Asia/Tbilisi**, never raw UTC.
- **Every domain error code maps to a designed state** — a generic "something went wrong" is a
  bug (doc 02 §5.4).

---

## 2. Picker application

### 2.1 Platform

Installable **PWA**, portrait-locked, Chrome on Android. Service worker for the app shell and
FCM push. Behind `ScannerProvider` (doc 02 §9.3) so it can move to Capacitor + ML Kit without
touching the UI if real-bottle scanning proves too slow.

### 2.2 Design constraints — these are functional, not decorative

The picker holds a phone in one hand and a 4-litre bottle in the other, in a warehouse aisle.

| Constraint | Requirement |
|---|---|
| **Touch targets** | ≥ 56 px. The primary action on any screen ≥ 72 px. |
| **One-handed reach** | Every primary action in the bottom third of the screen. |
| **Glanceable** | Item name ≥ 20 px semibold. Quantity is the largest element on the scan screen. |
| **Scan feedback** | Full-screen **green** or **red** flash, ≥ 400 ms. **No sound** (BR-84). |
| **No dense tables** | Cards and rows. Nothing horizontally scrollable. |
| **State is never ambiguous** | Yellow = mine, grey+lock = someone else's, green = done. |
| **Georgian first** | Default `ka`. Georgian text runs ~15–20% longer than English — no fixed-width labels. |

### 2.3 Screen map

```
/login ──► /clock-in ──► /orders ──┬─► /orders/:id ──► [Collection modal]
                                   ├─► /returns
                                   ├─► /return-to-shelf
                                   ├─► /stock
                                   └─► /profile
```

**Everything past `/clock-in` is gated** (BR-70). A picker who is not clocked in is redirected
there and sees no orders at all.

**`/login` is a screen most pickers see once** (BR-96). The phone stays signed in for 90 days
and every day of use renews it, so the daily ritual is clocking in, not signing in. The screen
says so under the button — a behaviour nobody is told about reads as luck — above BR-54's line
about one device at a time. Clocking in is unaffected and still happens every morning: staying
signed in says who the phone belongs to, not that somebody is on shift.

### 2.4 Persistent lock banner — the most important component

Rendered above every screen whenever `me.heldPosition` is non-null (BR-02).

```
┌────────────────────────────────────────────────┐
│ ⚠  აგროვებთ  ·  Yellow Pending                 │
│ MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ           │
│ ORD-10002  ·  5 / 12                           │
│ სხვა პოზიციას ვერ აირჩევთ სანამ ამას არ        │
│ დაასრულებთ ან პრობლემას არ დააფიქსირებთ.       │
│              [  სკანირება და დასრულება  →  ]   │
└────────────────────────────────────────────────┘
```

It explains *why* everything else is disabled. Without it, BR-02 reads as a broken app.

### 2.5 `/orders`

Header: name, team badge, `Completed Today / 7 Days / Month` (BR-51, positions not units).

Controls: **My Team** ⇄ **All Items** (BR-55 — All Items renders every card read-only with a
muted "სხვა განყოფილება" ribbon; no claim buttons render at all, rather than rendering disabled
ones) · **Active (n)** / **Past (n)** · search by order number, brand, article, or item name.

Sort: **urgent first, then oldest first** (BR-71). New orders arrive at the bottom.

**Order card**

```
┌──────────────────────────────────────────────────────────┐
│ 🔴 URGENT     ORD-10002                          0 / 2   │
│ ირაკლი შანიძე                            ▓▓░░░░░░░░░░    │
│ 🚚 ლაშა ტესტაძე  ·  2 ზეთები  (+2 სხვა)  ·  07:21      │
└──────────────────────────────────────────────────────────┘
```

The customer **name** is prominent because the picker writes it on the goods (BR-38). The
driver appears with a truck icon; shop orders show `🏪 მაღაზია` instead (BR-07). Progress is
the picker's own team slice (BR-48).

**Grouped distributor orders** (BR-10/BR-11) render as **one card** showing the combined count
and every underlying order number as small chips — one task to the picker, distinct orders to
the system.

### 2.6 `/orders/:id`

Position rows, not a table:

```
┌──────────────────────────────────────────────────────────┐
│ MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ                     │
│ 151776 · ზეთები                            12 ცალი       │
│                                    [ დაწყება ]  ← 72px   │
├──────────────────────────────────────────────────────────┤
│ AMC - ფილტრი ზეთის - MB CLS                              │
│ FOF-10091 · ნაწილები                        1 ცალი       │
│ 🔒 აგროვებს Marco Rossi                        (locked)  │
└──────────────────────────────────────────────────────────┘
```

A held position stays **visible with the holder's name** (BR-01) — not hidden, which would look
like data loss. A position with `hasBarcodes: false` renders disabled with *"შტრიხკოდი არ
არის — მენეჯერს ეცნობა"* (BR-61).

### 2.7 Collection modal — three tabs

Opened on claim. Tabs: **1. სკანირება** · **2. ვერ ვპოულობ** · **3. არასაკმარისია**.

**Tab 1 — scanning**

```
┌────────────────────────────────────────┐
│  ┌──────────────────────────────────┐  │
│  │      camera viewfinder           │  │
│  └──────────────────────────────────┘  │
│                                        │
│              5 / 12                    │  ← 48px, the largest thing
│         ▓▓▓▓▓░░░░░░░░░░░░              │
│                                        │
│  MOBIL - 05W40 - SUPER 3000 X1 - 4X4ლ  │
│  151776 · 🚚 ლაშა ტესტაძე             │
│                                        │
│  ბოლო სკანი: შეკვრა ×12  ✓             │
└────────────────────────────────────────┘
```

- **No manual quantity input exists anywhere in the UI** (BR-03). There is no number field to
  disable — it does not exist.
- Each accepted scan: green flash, count animates, last-scan line shows `×1` or `×12` so the
  picker sees the multiplier that was applied (BR-39).
- **Rejections** show full-screen red with the reason:
  - `WRONG_PRODUCT` → *"არასწორი პროდუქტი"*
  - `OVER_QUANTITY` → *"ეს შეკვრა შეკვეთაზე 8-ით მეტია"* — the server names the excess (BR-40)
  - `UNKNOWN_BARCODE` → *"შტრიხკოდი ბაზაში არ არის"*
- The camera keeps running after a rejection. The picker scans the right thing next; they do
  not have to dismiss anything.
- **Cooldown** lives in `ScannerProvider`: the same barcode is ignored for 1200 ms or until a
  different code is seen (BR-72). Ten bottles need ten presentations.
- On completion: green, `12 / 12`, auto-close after 1.5 s.

**Tabs 2 and 3 — discrepancies**

Tab 3 asks for the quantity actually found. Both warn **before** submitting when scans exist:

> *"5 ერთეული უკვე დასკანერებულია. დადასტურებით სკანი უქმდება და ეს 5 ერთეული უნდა
> დააბრუნოთ თაროზე."*

After submission the confirmation repeats how many units to re-shelve (BR-75), then the lock
banner clears and the picker is free (BR-15, BR-18).

### 2.8 `/returns`

Scan → `POST /returns/identify` → product card → two large buttons:

| **✓ ვარგისი** (green) | **✕ წუნდებული** (red) |
|---|---|
| Quantity, confirm. Reminder to shelve it. | Photo **required**, reason **required** (BR-29). |

The flawed path opens the camera for a photo — it cannot be skipped, and the submit button
stays disabled until both a photo and a reason exist.

**The photo is taken here, and there is no file input on the screen** (BR-97). A live
viewfinder with a shutter under it; pressing it freezes the frame into a still, with *"take it
again"* beside it. The bytes come from a video frame drawn into a canvas, so there is no
picker, no gallery, and nothing to attach. `capture="environment"` used to do this job and it
is only a hint — a browser is free to ignore it and offer the gallery, and where it did, a
damage report could carry a photograph of anything.

The camera is released the moment the shutter fires: the still is what fills the frame
afterwards, and a camera held open behind a form is the same class of mistake as the four
lifecycle defects in doc 06 §5. It costs the ability to file a damage report from a machine
with no camera, which is the rule working.

A separate entry point, **"წუნდებული თაროზე"**, posts to `/flawed/shelf-found` — visually
distinct, because BR-30 means this one reduces stock and the customer-return path does not.

**Under the viewfinder: "შტრიხკოდის გარეშე"** (BR-94). Accumulators carry no barcode, so this
opens a name box that searches the catalogue as the picker types — every word narrowing it —
and the picker **chooses a row**. There is no free-text name anywhere in the flow: the record
has to carry the product a scan would have written, or no report can add it up.

It sits **under the camera, not beside the two kind buttons a screen earlier**. Nobody knows a
box has no barcode until they have turned it over looking for one, which is what they are doing
while that screen is open. It is on both paths — good and flawed, customer return and
shelf-found — and everything after the product is chosen is identical to the scan flow.

Two states earn their place: nothing is requested under **two characters** (one letter matches
most of the catalogue and costs a request per keystroke), and the **count sits beside the
page**, because twenty-five rows with no total read as the whole answer when the product wanted
may be the twenty-sixth.

### 2.9 `/return-to-shelf`

Flat list, no team filter (BR-49). One button per task, no scanning (BR-19). Empty state:
*"დასაბრუნებელი არაფერია"*.

Each card names **why** the units are loose, in a sentence rather than an identifier. Six
reasons map to four sentences: the two `not_flawed` values (BR-93) share one, because what
separates them — whether shelving credits 1C — is invisible to the picker, who carries the same
unit to the same shelf either way. The one they do need is that a cleared report is in the
damaged-goods area and not at the counter.

### 2.10 `/stock`

Search by name, brand, or article. Card per product: **სულ / დაჯავშნილი / ხელმისაწვდომი**.
**The brand shows on every card**, because an article on its own no longer names one thing
and two cards reading `1234` with nothing to tell them apart is worse than no search at all
(`BR-90`).
**No prices** (BR-33) — the field is absent from the picker's response entirely.
`503` renders *"1C დროებით მიუწვდომელია"* with retry; nothing else in the app is affected.

### 2.11 `/profile` and clock-out

Stats, team, language toggle, clock-out. Clock-out while holding a position shows the
`HOLDING_POSITION` error with a direct link to that position (BR-04) rather than a dead end.

---

## 3. Manager application

### 3.1 Platform

Desktop web, at least 1280 px. Left sidebar navigation, dense tables, keyboard-friendly.
Live updates come from **polling every 3 seconds** (10 s for the queues), with `ETag` so an
unchanged screen costs a `304`.

### 3.2 Screen map

```
/dashboard  /orders  /issues/not-found  /issues/insufficient
/flawed  /pickers  /catalog/articles  /catalog/barcodes  /reports
```

Sidebar badges show live unread counts for the two issue queues and the flawed register.

### 3.3 `/dashboard`

Four regions:

1. **On shift now** — each clocked-in picker, team, what they hold, how long they have held it.
   **A position held over 15 minutes highlights amber** — the practical signal that someone is
   stuck, and the trigger for force-release.
2. **Order flow** — active / completed today, by channel, with the urgent count.
3. **Needs attention** — open issues, flawed items awaiting write-off, products with no
   barcode (R-10), unreviewed products (BR-36). A line the WMS could not resolve to one
   product (`BR-91`) arrives here too, and needs nothing new: it has no barcodes, so it is
   already a catalogue gap, and `BR-89`'s link is how a manager answers it.
4. **System health** — outbox depth, oldest undelivered event, last 1C contact. Turns red on
   `outbox.stalled` (R-9).

### 3.4 `/orders`

Filterable table: number, customer, channel, driver, priority, progress, assignee, age.
Row actions: **assign / unassign / reassign** (BR-74), **set priority** (BR-08), expand to
positions, **force-release** a held position (BR-06).

Grouped distributor orders show a group chip; expanding reveals each underlying order
separately — the manager must be able to see through the presentation layer (BR-11).

### 3.5 `/issues/not-found` and `/issues/insufficient`

**Two separate pages**, as the business specified — not one page with a filter.

Each row: item, brand, article, order, customer, picker, time, and for shortages **quantity required
vs found**.

The **Forward** action requires a comment (BR-16); the button stays disabled until one is
typed. Forwarding **sends the discrepancy to 1C** (BR-16) and shows:

> *"გადაგზავნილია. ოპერატორმა უნდა შეასწოროს შეკვეთა 1C-ში."*

The row then shows a **Sent to 1C** state with the time, so the manager can tell the difference
between a discrepancy nobody has looked at and one the operator already has. Resolution arrives
later and automatically when the matching 1C update lands (BR-17), and the row moves itself to
Resolved with an *"1C-დან"* marker.

If the outbox has not yet delivered the event, the row shows **Queued** instead. The manager
must be able to see that 1C has not received it, because the natural assumption after clicking
Forward is that the operator already knows.

### 3.6 `/flawed`

Cards with photo thumbnail, product, **source badge** (`კლიენტის დაბრუნება` vs `თაროზე
ნაპოვნი` — BR-30), reason, picker, time.

**Write off** requires a comment (BR-56). It is **terminal and irreversible**, so it confirms
explicitly. There are no other dispositions in the UI, because there are none in the business
(D-12).

**Not damaged** is the other outcome and it is not a disposal — a correction, for a report that
was mistaken. Same dialog, same mandatory comment, and deliberately **not** styled red: it
takes nothing away. Its confirmation says what will happen, because both consequences are
invisible from the register. The unit joins the **return-to-shelf** list for a picker to put
back (BR-93), and for a **customer return** only, shelving it tells 1C the stock is available
again — that second line appears on the source that has the consequence and not on the other,
the same asymmetry the source badge already carries.

Purged photos show a placeholder: *"ფოტო წაიშალა (14 დღე)"* (BR-79).

### 3.7 `/pickers`

Table with today / week / month counts (BR-51), team, shift state. Create, edit, change team,
**deactivate** (BR-86) — there is no delete button anywhere.

**Reset password** (BR-95) is on every open row but your own. It is two dialogs: a confirmation
saying what will happen, then the temporary password itself — large, monospaced, with a Copy
button, and a line saying it will not be shown again. Close is the only control on the second
one, because a button beside a credential invites the click that dismisses it before it has
been read. The two hold **separate state**: the first version shared it, and closing the
confirmation wiped the password that had just replaced it on screen.

It is absent on your own row and on closed accounts, the same reasoning as **deactivate**: no
button is better than one that always fails.

Detail view: KPI over time, shift history, recent scans, discrepancies raised. Per doc 01 §14,
this view is framed around **discrepancy frequency and time per position**, not a mis-pick
rate — which reads zero by construction (BR-03) and would be misleading to display.

### 3.8 `/catalog/articles`

Three tabs, and the first two are the ones that matter:

| Tab | Why it exists |
|---|---|
| **გადასამოწმებელი** (unreviewed) | Every new product defaults to `parts` (BR-36). Until confirmed here, a new oil is sitting in the wrong queue. **Badged in the sidebar.** |
| **შტრიხკოდის გარეშე** (no barcode) | These products will block a position the instant one is ordered (BR-61, R-10). |
| **საერთო არტიკული** (shared article) | Articles carried by more than one brand (`BR-90`). Nothing is wrong with them. They are listed because they are the only rows where an order line's brand has to be read, and therefore the only rows that can ever stop and ask a manager. |
| **ყველა** | Search and edit. |

Department is a three-way control — **ზეთები / ნაწილები / ორივე** — and setting it marks the
article reviewed.

### 3.9 ~~`/catalog/barcodes`~~ — removed 2 October 2026

Barcodes come from 1C (BR-37), so there is nothing to manage here. Each product's codes are
visible, read-only, from its row on `/catalog/articles`, and the **Export** — the department
mapping (BR-46) beside the codes held from 1C — moved to that screen's header.

### 3.10 `/reports`

Date range → summary tiles (completed orders, items sold) → revenue by channel and driver →
line-by-line movement table (sent / returned good / flawed). A report a manager has cleared
counts as damage nowhere — it was the report that was wrong, not the unit — and a cleared
customer return counts as returned good instead, which is what BR-93 tells 1C about it.

**Print / Excel / PDF.** Amounts post-discount, VAT-inclusive, VAT shown separately (BR-43) —
the on-screen numbers must reconcile line-for-line against a 1C printout, or managers stop
trusting the app.

---

## 4. State management

| Concern | Tool |
|---|---|
| Server data | TanStack Query, with `refetchInterval` for the polled endpoints. The cache is the state |
| Session / current user | React Context from `GET /me` |
| Held position | Derived from `me.heldPosition` — **never** duplicated in local state |
| Scanner | Local component state |
| UI preferences | `localStorage` (language, team/all toggle) |

**No Redux, no global store.** The one piece of state that could genuinely corrupt behavior —
which position the picker holds — is **owned by the server and never mirrored**. Any local copy
would eventually disagree with a force-release, and the app would let a picker act on a
position they no longer hold.

Invalidate on: poll response, scan result, claim, discrepancy, window refocus.

---

## 5. Offline and error handling

Per doc 02 §9.1: **claiming and scanning require the network** (D-3).

| Situation | Behavior |
|---|---|
| Request fails, network down | Retry with backoff up to 30 s; persistent banner *"ქსელი არ არის — ვცდილობთ"* |
| Still failing after 30 s | Error state with a manual retry button |
| Offline | Cached lists stay readable, marked stale; **all action buttons disable** |
| Scan retry | Same `clientUuid` — the server deduplicates, so a lost response cannot double-count |
| Polling fails | Back off to 10 s, then 30 s. Show a stale-data marker. Resume the normal interval on the first success |

The scanner must never enter a state where a picker cannot tell whether their scan counted.
When in doubt the UI shows the server's count, not an optimistic local one.

---

## 6. Accessibility and quality bar

- **Contrast is two numbers, not one.** Text is **≥ 4.5:1** (WCAG 1.4.3). The visible boundary of
  an interactive component — the ring on an input, a secondary button, a segmented track, a
  checkbox — is **≥ 3:1** (WCAG 1.4.11), measured against whatever sits behind it.

  This line read "Contrast ≥ 4.5:1" until 31 August 2026, and one number produced one discipline:
  the text floor was enforced rigorously and argued value by value in `theme.css`, while every
  control in both applications drew its edge at `neutral-300` — **1.42:1 to 1.48:1**, less than
  half the floor it should have had. The focus ring was the exception, and it is the exception
  that shows the cause: it is the one boundary specified separately, and the only one that passed.

  A card edge, a table rule and a divider are **not** covered by the 3:1 floor — they are
  decoration, and doc 08 §2's rule about which grey a line gets still governs them. The question
  is whether the line is telling somebody where a control is.
- **Never color alone** — the red/green scan states carry an icon and text, because red/green is
  the most common color-blindness pairing and this is the app's primary feedback channel.
- Full keyboard navigation in the manager app.
- Georgian and English both pass visual review at every breakpoint; no clipped labels.
- No layout shift on scan feedback — the flash overlays, it does not reflow.
- Every list has a designed empty state and a skeleton loading state.

---

## 7. Build and delivery

```
pnpm --filter picker  dev | build      → dist/picker
pnpm --filter manager dev | build      → dist/manager
```

Both served by Caddy as static bundles. The picker build emits a service worker and manifest
(installable, portrait-locked, standalone). Environment: `VITE_API_URL`, `VITE_FCM_*`.

**Definition of done for any screen:** every documented state renders (loading, empty, error,
offline, permission-denied) · both languages · every relevant `BR-nn` has a Playwright
assertion · and the picker screens have been used on the real phone, in the aisle, one-handed.
