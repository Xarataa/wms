# 08 — The frontend redesign

**Branch:** `refactor/shared-ui-tokens`, off `fix/code-review-findings`.
**Status:** every screen in both applications is on the system, and the rules
are enforced by a lint rule and by CI rather than by remembering them.
**§3.0 is the ordered list of what is left**, and the first item on it — §3.10,
the surfaces still drawn by hand — is where to pick up.

**Last verified green** on the combined branch, everything below in one pass:

| | |
|---|---|
| Backend | **852 passed** |
| Frontend tests | 199 shared + 33 picker |
| Typecheck · lint | clean, all three workspaces |
| Production build | exit 0, both apps exported, all 14 manager routes static |

The build is the one worth re-running after any change to a page that reads the
URL: a static export cannot prerender `useSearchParams` without a Suspense
boundary, and that failure appears at build time and nowhere else.

This file is the handover. §1 is what changed and why, §2 is the rules a new
session has to follow to stay consistent, **§3.0 is what is left in order**, and
§4 is what goes wrong when more than one session works in this tree at once —
which is not hypothetical; five were, the night §4 was written.

Doc 05 still specifies the screens and nothing here overrides it. Doc 06 §7a is
the *project* plan and is the wider list: this file covers the frontend only.

---

## 1. What was done

The first pass, in three phases. **Its first seven commits were deliberately
invisible** — tokens, density, components, feedback — which is the right build
order and also why the app looked unchanged for a long stretch. The visible work
starts at `f953229`. A second pass then took §3.1–§3.6, and the two entries
below it are the line weights, which came from a screenshot rather than from
reading the code.

| | Commit | What it did |
|---|---|---|
| 1 | `e2c0d9f` | Tokens land: semantic ramps, radius scale, **density**, the display face |
| 2 | `e1da4de` | `SegmentedControl`, written once instead of four times |
| 3 | `e48fd50` | `Button` loses `size`; every control sizes itself from the page |
| 4 | `1c96657` | `Toaster` · `ConfirmDialog` · `Modal` header/footer |
| 5 | `21aa3d0` | `Card` — seven shells to one — and amber given one meaning |
| 6 | `30888d5` | Removing a barcode asks first |
| 7 | `f953229` | `Icon`: 23 marks, and the emoji gone |
| 8 | `241f476` | The serif starts doing the job it was loaded for |
| 9 | `983afe8` | The orders table reads as a list, not a form |
| 10 | `c3341f8` | The dashboard's counts become links |
| 11 | `631a9a0` | The type scale, and a grouped shell |
| 12 | `7647090` | Table rows become a line you can see — see §2 |
| 13 | `160b846` | Card edges, against the page they sit on rather than against white |

### The three ideas worth keeping

**Density is an application property, not a caller's choice.** `Button` used to
carry three sizes and a comment reading *"never use `sm` in the picker app"* —
a thing to remember at fifty-nine call sites. `data-density` on `<html>` makes
it structural: `compact` for the manager, `touch` for the picker, and a 36 px
button now **cannot** reach a phone because nothing in that app can ask for one.

**Amber means exactly one thing: a person owes a decision.** `Badge`'s `mine`
and `warning` tones were the same amber, and both places the manager used `mine`
paired it against `warning` — so a position held two minutes and one held twenty
looked identical, and doc 05 §3.3's fifteen-minute signal had nothing to
escalate *from*. Holding is `locked` now; stuck stays `warning`.

**Nothing is confirmed by accident.** `ConfirmDialog` carries the rule so it is
cheaper to follow than to skip: *anything that changes another person's work, or
that a picker at a shelf would notice.* Force-release and barcode removal joined
write-off.

### Defects fixed on the way

- Typing in the manager's order search **blanked the whole table on every
  keystroke** — the search box fed the query key directly, so each letter was a
  new query and a new query is `isPending`.
- The picker's sign-in and password fields were **44 px**, under doc 05 §2.2's
  56 px floor, on the one device the floor exists for. `Field` was `min-h-11`
  for both applications.
- The manager app had **no live region anywhere**: assigning an order, changing
  a priority and moving somebody between teams all fired silently.
- `Modal` pushed its own Close button below the fold — 729 px of content in a
  667 px box with *three* barcodes in it.
- The navigation landmark was labelled with the name of its own first link.

---

## 2. The rules

Read `shared/src/ui/theme.css` first; it argues for itself and this is a summary.

### Colour

Four roles, and **red is not decoration**. Red is rejection, write-off and
danger — BR-84 makes a full-screen red flash the scanner's answer — borrowed
for brand accent only where nothing can be mistaken for a warning: the focus
ring, the active navigation marker, links, the wordmark's stripes.

| Role | Means |
|---|---|
| `neutral` / `locked` | Information. Somebody holds this; it is resolved; they left |
| `attention` | A person owes a decision. **Nothing else is amber** |
| `done` | Accepted, completed, scanned in |
| `danger` (the client red) | Rejected, blocked, terminal |

`attention-*` and `done-*` are WMS-matched. **The migration off the stock
Tailwind `amber-*` and `emerald-*` is finished** — this said "~50 places and
should migrate as screens are touched" for a good while after the count reached
**zero**, and would have sent somebody hunting for sites that no longer exist.
Every `amber` or `emerald` string left in the tree is prose in a comment.

A fifth line was added to the table on 31 August 2026: `--color-control-edge`,
the boundary of an interactive control. It is not a tone — it is the 3:1 floor
WCAG 1.4.11 puts under an input's ring, a secondary button's outline and a
segmented track, which doc 05 §6 did not encode until that date and which every
control in both applications was therefore missing. See `theme.css`, which
carries the measurements.

### Density — never write a pixel height on a control

```
                default        prominent
compact  (mgr)   36 px          56 px
touch    (pkr)   56 px          72 px
```

Controls read `--control-h`, `--control-px`, `--control-text`,
`--control-leading`, `--field-h`. `prominent` means *the* action on this screen,
one per screen or none. It is not a size.

#### And never write no height either

The heading above was enforced and its mirror was not. A hard-coded `min-h-11`
was a lint error; a control with **no height at all** was nothing, and that is
where **five** of them ended up at **18.8 px** — `text-label` is 13 px on a 1.45
leading, and a link-styled button carrying nothing else renders exactly that. A
sixth was 22.8: `text-meta` and `py-0.5`, which is the same failure wearing two
pixels of padding. WCAG 2.2 §2.5.8 asks for **24×24**, and its exemption for a
link inside a sentence does not reach any of them: they are standalone controls
in list rows, dialogs and a sign-in header.

**The picker app never had one**, which is the argument for a rule rather than
six fixes. Both applications carry the same language toggle on sign-in; the
picker's sets `--control-h` and says in a comment why, the manager's did not,
and nothing but memory connected them.

Two tokens satisfy the floor and there is no third:

| | |
|---|---|
| `--control-h` | Almost everything. 36 px at a desk, 56 on a phone |
| `--target-min` | **24 px, and it does not vary by density.** A pill in a dense table whose non-interactive twin sits beside it |

`--target-min` exists for one shape and the orders screen's `GroupChip` is it:
the same component returns a plain `Badge` when there is nothing to expand, the
two sit in the same column on adjacent rows, and `Badge` is `px-2 py-0.5` at
20.8 px. A 36 px pill beside a 20.8 px one reads as a defect rather than as an
affordance. It is **deliberately absent from the touch block** — a floor that
moves is not a floor, and the picker has no use for it in any case because
nothing in that application is able to ask for less than 56 px.

**Padding is not a floor**, and the rule refuses it on purpose. `py-1` on 13 px
text reaches 26.8 px and `py-0.5` reaches 22.8: two of the eight sites were
passing on padding nobody chose, which is precisely how the next one fails.

### Type — eight roles, named by job

`count` · `display` · `title` · `heading` · `body-lg` · `body` · `label` · `meta`

`body` is 15 px (manager default), `body-lg` 17 px (picker default). `count` is
48 px and belongs to exactly one thing — doc 05 §2.7's scan counter, which that
document specifies as the largest element on its screen. The serif
(`font-display`, Noto Serif Georgian) goes in **two places only**: page titles,
and the name of the thing a screen is about — the customer name on a picker's
card (BR-38) and the item name on the scan screen (doc 05 §2.2). Never on
numbers, never on `ScanFeedback`, never on the wordmark.

**Two rules specific to Georgian.** No `uppercase` on headings: measured against
the running app, it shouts in English and does nothing at all to Mkhedruli, so
one rule produced two designs. No letter-spacing on Georgian — the script is not
drawn for it.

### Geometry

`--radius-control` 8 · `--radius-surface` 12 · `--radius-overlay` 16 · `full`
means a number and nothing else. **Hairline, never a shadow** — shadows are for
things floating over the page, and a border survives the print stylesheet.

#### Which grey a line gets, and why it is two answers

There is one rule and it is about **what the line sits on**, not what it is
part of:

| Line | Grey | Sits on |
|---|---|---|
| A rule *inside* a white surface — table rows, the sheet's tab rule, the sidebar's right edge, a header underline | `neutral-200` | white |
| A **card edge** — anything with a full border separating a surface from the page | `neutral-300` | `neutral-50` (manager) or `neutral-100` (picker) |
| A table's **header** rule | `neutral-300` | white, and a step above its own rows on purpose |

Both were wrong in the same direction and were reported from a screenshot, not
found by reading:

- Table rows were `neutral-100` — **#f5f5f5 on white, a two per cent step**,
  which at a normal viewing distance is not a line. The people screen read as
  one block of names. The comment defending it was right that *"a row of equally
  heavy lines turns a list back into a grid"*, and had taken that one shade too
  far: the answer is a **lighter** rule than the header's, not an absent one.
- Card edges were `neutral-200`, which is correct on white and wrong here — a
  card edge is between the card and the page, and on the picker's `neutral-100`
  page that measured **1.16:1 against its own background**.

Measured after, from the running app: rows `lab(96.5)` → `lab(90.95)`; picker
card edge 1.16 → 1.36 against its page, manager 1.21 → 1.42.

**Do not "fix" the single-edge rules to match.** They are on white, where 200 is
already visible and 300 starts drawing boxes around everything.

### Offline — a button that opens a form is not a button that writes

`Button` disables `primary`, `danger` and `done` when the connection is down
(doc 05 §5), because those are the three colours everything that writes wears.
**Eight controls across both applications carried one of them with no network in
the handler at all**, so a dropped connection refused a step that needs no
server. (Counted from `worksOffline` in the tree — the review that found them
said seven in prose and listed eight.)

The worst was the picker's good/flawed pair on `/returns`: offline, a picker
could not reach the photo-and-reason form — the one screen whose entire purpose
is being filled in *at* the damage, which is why it opens the phone's camera
with `capture`. Two others were not even a lost step: the label sheet's **Print**
needs no server, the sheet is already rendered; and one of a pair on `/flawed`
was gated while its twin beside it was not, splitting a decision the comment
above them calls one.

The rule, and it is cheap to apply: **a control that opens a form or a dialog
takes `worksOffline`, and the refusal belongs on the submit inside it.** Gate
the write, not the way in.

Closed in `fd531d3` (the picker pair) and `fc8b3d6` (six manager sites) — **by
reading `Button`, not by watching it.** `needsServer = !worksOffline && (…)`
makes each of these a one-line consequence, which is why the change was safe to
make in bulk; but nothing here has been seen offline in a browser. Not the eight
that now open, and not the submits inside them that still have to refuse. That
is the phone pass below, and this is one of the things it should look at.

### Motion — reduce it, do not abolish it

`theme.css` carries a `prefers-reduced-motion: reduce` block, and the whole
animated surface of both applications is three things: two `animate-spin` —
`Spinner`, and the one `Button` draws inline while `busy` — and the
`animate-pulse` on `skeletonBar`.

**Do not replace it with the usual reset.** The widely copied version kills
every transition and animation in the document, which treats a colour fade as
if it were a parallax. WCAG 2.3.3 is about *motion* — something crossing the
screen or spinning — not about a change of paint, so the six `transition-colors`
and the one `transition-opacity` are deliberately untouched: a button that
changes colour instantly on hover feels broken and helps nobody.

**The spinner slows to 2.4s rather than stopping.** `Button` already argues
this: the two states people get wrong are "pressed twice" and "looks dead", and
a frozen spinner on a busy button is the second one. It is the only signal that
a claim or a scan is in flight. The skeleton is stopped outright, because a
placeholder reads as a placeholder for being a blank shape where text belongs,
not for pulsing.

The rules are **unlayered on purpose**. Tailwind 4 emits its utilities inside
`@layer utilities`, and an unlayered rule beats a layered one whatever the
source order — verified by putting one in a stylesheet placed first in the
document and watching it still win — so these hold without `!important` and
without depending on where the file is imported.

### Icons

24×24, 1.75 stroke, round caps, no fills, always `currentColor`. `aria-hidden`
unless given a `title`. **No emoji, ever.** Never shape alone: an icon
accompanies a word, and the word is what gets read.

### Components

`shared/src/ui/` — import these, never rebuild them:

`AppShell`-adjacent: `Wordmark` `OfflineBanner` `Toaster`
Surfaces: `Card` `EmptyState` `Table` `Th` `Td` `Tr`
Controls: `Button` `Field` `SegmentedControl` `Stepper` `Icon`
Overlays: `Modal` `ConfirmDialog`
Feedback: `Badge` `Spinner` `announce()`
Class strings: `inputSurface` `skeletonBar`

The last two are not components, and that is the point: `Field` is right
wherever a control has a visible label, and what is left are the fourteen that
legitimately cannot be it — a search box whose placeholder is its label, a
`<textarea>`, a `<select>`, a number box two columns wide. A component wrapping
four element types is a worse abstraction than a shared decision about what they
look like.

Three joined in the second pass. `Table` is **styling only** — see §3.4 for why
it is not a `DataTable`. `Stepper` is the quantity control from the returns and
discrepancy screens, and it is not the manual quantity input BR-03 forbids: that
rule is about a number typed where a *scan* decides it, and there is still no
such field on the scan tab. `Button` also grew a `done` variant, the one green
control in either app, because doc 05 §2.8 asks for it by name.

---

## 3. What is left

**Read §3.0 and stop there unless you need the reasoning.** Everything after it
is either finished work kept for what it cost, or the detail behind one line of
the list.

### 3.0 In order

Nothing here is blocked by anything above it, so this is a sensible order rather
than a required one. Sizes are the honest guess of somebody who has just done
the neighbouring work.

| | What | Where | Size |
|---|---|---|---|
| ~~1~~ | ~~**Buttons and inputs**~~ — **done 31 Aug**, and it was a contrast floor rather than a line weight | §3.9 | — |
| ~~1~~ | ~~**Target size**~~ — **done 1 Sep**. A fifth lint ban and a new `--target-min`; eight sites, not the six the review counted | §3.11 | — |
| ~~1~~ | ~~**The two index pages**~~ — **done 1 Sep**. `HubIndex`, built from `NAV` rather than from a second list | §3.11 | — |
| ~~1~~ | ~~**The content ceiling**~~ — **done 1 Sep**. `min-w-[1280px]` had no counterpart above it | §3.11 | — |
| ~~1~~ | ~~**Reduced motion**~~ — **done 1 Sep**. Three animations, and deliberately not the usual reset | §2 | — |
| 1 | **The surfaces still drawn by hand**, because `Card`'s `as` takes no `<li>` | §3.10 | half a day |
| 2 | **The English layout pass** — four manager screens are done, the rest are not | §3.6 | half a day |
| 3 | **The Georgian review**, which now has two named items rather than a general ask | §3.6 | with doc 06 §7a step 9 |
| 4 | **The phone, in the aisle** — doc 05 §7's definition of done, and only the user can run it | §3.6 | doc 06 §7a step 12 |
| 5 | Two backend findings still written down and unfixed | §3.8 | small, independent |
| 6 | **Name the picker's secondary text size** — see below | §3.2 | half a day |

**Two of §3.8's four are closed and two are not.** `Rejection.boundTo` is still
dead through six layers, and the lazy import in `apps/reports/views.py` still
guards a cycle that **does not exist** — checked on 31 August:
`apps/picking/views.py` imports nothing from `reports` in either direction, so
that one is a hoist.

**A new entry, item 6.** The picker's cards and the scan screen's three tabs
both step down to sizes the picker's own ladder does not name — `text-body`
(15 px, which `theme.css` calls *the manager's default*) and `text-label`
(13 px). The picker runs 17 → 13 → 12, so 15 is a rung with no picker meaning,
and 13 is the smallest thing on the screen that decides a BR-72 outcome. Either
move these to `label`, or admit the picker wants a secondary body size at arm's
length and give it a name — the move that earned `count` its place as an eighth
role. This wants a decision, not a sweep.

**Three overflows were found and fixed on 31 August, and they were one bug.**
A `flex-1` item cannot shrink below its own content unless it is also
`min-w-0` — so a long Georgian label widens the page instead of wrapping. It hit
the BR-11 group chip on the picker's order card (+24 px at 375 px, taking the
fixed navigation's fifth tab off the screen), `SegmentedControl`'s track (17 px
past its own container), and the bottom navigation itself (**Profile 33 px
off-screen at 320 px**, and because the bar is `fixed` nothing scrolled and no
scrollbar reported it). The scan screen's tabs carried the same construction at
*exactly* zero slack — 3 × 125 px in 375 px — and were fixed before they failed.
**If a new control uses `flex-1`, give it `min-w-0` and let the label wrap.**

**Two things in that list are not code and cannot be delegated to a session.**
The English pass needs somebody to look at screens; the aisle test needs a
person, a phone and a warehouse. Everything else is ordinary work.

**What is *not* on the list, deliberately:** the manager's expanding order row
(§3.10). It looks like item 1 and must not be folded in with it.

---

§3.1 to §3.5 are **done**, in the second pass. They are kept below rather than
deleted, because what each one turned out to cost is the useful part.

### 3.1 The picker's screens — done

All eight routes. Four hand-drawn shells became `Card`; the two switches on
`/orders` and the language toggle on `/profile` became `SegmentedControl`; the
three steppers became one; the returns screen's green and red buttons became
`Button`s at `prominent` rather than a typed 72 px.

Two things worth carrying forward:

- **The emoji were not gone.** `f953229` took them off the order cards and
  stopped there. The lock banner still drew a `⚠`, a held position a `🔒`, the
  scan flash `✓` `✕` `✓✓` at 90 px, and three steppers `+` and `−`. Seven marks
  were added to `Icon` to finish it.
- **`opacity-60` is a contrast bug, not a style.** The read-only order card used
  it, and `neutral-600` at 60% over white measures **2.92:1** against doc 05
  §6's 4.5 floor. `Card`'s `muted` tone says the same thing at 7.49:1.

### 3.2 The type scale — done, both applications

Neither app has a stock Tailwind font size left in it, and that includes the
shared components, which were themselves among the worst offenders — `Field`'s
two inputs were `text-base`, which is 16 px in *both* applications where the
picker wants 17 and the manager 14. They read `--control-text` now.

**This section first claimed less than it should have.** It was written after
grepping for `text-sm` and `text-xs`, which were indeed gone — and a dozen
`text-xl`, `text-2xl` and `text-3xl` sites were not, across seven files nobody
had looked at twice. §3.6's lint rule is what found them, before it was even
switched on. Writing the rule is a better audit than running the audit.

**The scale grew an eighth role.** Doc 05 §2.7 specifies the scan counter at
48 px and as the largest thing on its screen; the seven roles stopped at
`display`'s 32, so that one number had been an off-scale `text-5xl` since the
screen was written. It is `count` now, and there should never be a second one —
a screen with two largest things has neither.

The warning above held: it was done per screen. Column headings are `label` and
cells are `body`, page titles are `title` and section headings `heading`, and a
timestamp beside a name is `meta`.

### 3.3 The remaining manager screens — done

People, flawed, both issue queues, all three catalogue pages, reports. Note that
`dashboard` and `orders`, listed here as already done, still carried 3 and 5
`text-sm` sites — "done" in the first pass meant layout and hierarchy, not the
scale.

### 3.4 Table primitives — done, and still not a `DataTable`

`Table` · `Th` · `Td` · `Tr`, styling only. The eight tables disagreed about
`py-2` against `py-2.5` against `py-1.5`, `pr-3` against `pr-4`, and a header
rule four of them drew and one did not. The markup stayed where it was; the row
rhythm is `--row-py`.

The argument against the config-driven version stands and is worth re-reading
before somebody tries: these tables have expandable rows, a totals footer,
grouped headers and a checkbox column that drives a print job.

### 3.5 The risk rule — done

Write-off, deactivate and the picker's release are on `ConfirmDialog`. Write-off
hands BR-56's mandatory comment to `reason`, which is the point of that prop —
the disabled-until-typed rule was written out on the flawed screen and again on
the issue queue.

Only write-off is `destructive`. Releasing a position loses nothing and marking
something *undamaged* moves no stock; red on either teaches somebody to hesitate
over the safe outcome.

### 3.6 Lock it — the rules are in, the three reviews are not

Both applications were clean *today* and nothing stopped the next screen from
not being. That is closed.

**The lint rule** — `shared/eslint-design-rules.mjs`, imported by all three
ESLint configs. Five bans outside `shared/src/ui/`, each naming its
replacement, because a lint error that only says "no" gets a disable comment:

| Banned | Reach for |
|---|---|
| `text-sm` and every stock Tailwind size | the eight-role scale |
| `rounded`, `rounded-lg`, `rounded-r-xl` | `rounded-[var(--radius-*)]` |
| `min-h-9` and above | `--control-h`, `--control-h-lg`, `--field-h` |
| `ring-neutral-*` | `inputSurface`, or a border |
| `text-label`/`text-meta` on something pressable, with no `min-h-` | `--control-h`, or `--target-min` for a pill |

**The fifth is a different shape from the other four and that is the point.**
Those are true of any class string anywhere — a stock font size is wrong on a
`<span>` for the same reason it is wrong on a `<button>` — so they select bare
`Literal` and `TemplateElement` nodes. Target size is only true of something you
can press, so the selector has to say so:
`JSXOpeningElement[name.name="button"] JSXAttribute[name.name="className"] …`,
once each for `button`, `a` and `Link`. Without that scope it would fire on
every `<label className="text-label">` in the tree, and a rule that shouts at
labels is a rule that gets switched off by lunchtime.

**It is also the reason a grep could not have found these.** Three of the eight
sites write `onClick={() => …}` above their `className`, and the `>` inside the
arrow function ends any `<button[^>]*className=` search before it reaches the
attribute — a hand search returned six and was quietly missing a quarter of the
answer. The AST does not have that problem. This is §3.2's lesson a second
time: writing the rule is a better audit than running the audit.

**What it does not catch, written down rather than rediscovered.** It reads one
string at a time, so a class list split across an array —
`["text-label", "min-h-[var(--control-h)]"].join(" ")` — is judged a fragment at
a time and the fragment carrying the size looks bare. Nothing is written that
way today and keeping a size and its floor in one string is fair to ask, but it
is a false positive rather than a rule, and there is a test that asserts the
behaviour so the next person meets it in the suite rather than in an afternoon.

Three things about the older four are worth knowing before changing them.

**It matches string literals, so comments are invisible to it.** Deliberate:
half the files here discuss the classes they used to carry, and that prose is
the most useful part of the change. A grep flags it; the linter does not.

**Every pattern is bounded by `(?<![\w-])` and that is load-bearing**, not
tidiness. A word boundary matches `text-lg` *inside* `--control-text-lg`,
because a hyphen is not a word character — so the naive rule fires on the exact
token it is telling people to use, and the only way out is to stop using it.

**The bans stop where the reason stops.** `rounded-full` and `rounded-none`
are allowed — a pill is a number, and `none` is a removal the label sheet's
print stylesheet needs. `min-h` below 9 is allowed, because doc 05 §2.2's
smallest control is 36 px, so `min-h-6` reserving a line of text cannot be
somebody hard-coding a button. **No `eslint-disable` for a design rule remains
in either application**, and the sentence here should say which rule it is
counting: it read "there is one `eslint-disable` in either application" when
there were three — the other two are `@next/next/no-img-element`, a different
rule entirely, and are still there.

The design-rule one was on the orders screen's assignee dropdown, and it argued
its case well: that control grows a frame on hover, and a border would move
every row under the pointer by two pixels where a ring is drawn outside the box
model and does not. It became unnecessary rather than wrong. The ban is on
`ring-neutral-*` because a control's edge is not a surface's, and that control
now reaches for `ring-control-edge` — the thing the ban exists to point at.

`design-rules.test.ts` lints sample strings through the real ESLint rather than
re-testing the patterns beside a copy of them, and it has been checked by
sabotage — breaking one pattern fails one test.

**The ka/en check already existed.** `i18n.test.ts` has held both directions of
key-for-key, plus blank strings, mismatched placeholders and Georgian values
that are still English, since the file was written. What did not exist was
anything *running* it: this repository had no CI at all. `.github/workflows/ci.yml`
now runs the backend suite, both frontend suites, both typecheckers, the
contract freshness check, the lint and both builds.

Three reviews remain, and none of them is code:

- **The English layout pass** doc 05 §6 asks for. Every layout in both passes
  was built against `ka` and **none of it has been looked at in `en`**. Georgian
  runs 15–20% longer, so English is the language with slack in it — which makes
  it the one where a fixed width or a truncation hides rather than shows.

- **The Georgian review** doc 02 §5.7 has had outstanding since before this
  work. It now has two specific items rather than a general ask, and both were
  written by an AI rather than a speaker:

  - **The plural singulars.** Twelve `key.one` entries in `ka.json` repeat their
    base string, on the understanding that a noun after a numeral does not take
    the plural in Georgian. A test asserts the sameness deliberately, and its
    comment says to delete a key from the test rather than the test itself if
    one ever legitimately differs. If that understanding is wrong, the test is
    where to start.
  - **`orders.viewLabel`** — `ნაჩვენები პოზიციები`, added to name the picker's
    team/all switch for a screen reader. Written by a session that mistyped it
    twice while writing it and caught both.

- **Neither pass has been driven on the phone.** Doc 05 §7's definition of done
  asks for the picker screens one-handed in a real aisle, and every number in
  §2's density table is a guess until then. This is doc 06 §7a step 12 and only
  the user can run it.

### 3.7 The seven findings — all closed

**All seven are closed.** They stay listed because three of them were not what
the entry said they were, and that is the part worth keeping: one was already
fixed, one had a test arguing the opposite for a reason that had since expired,
and one named three screens when there were seven — the two it missed being the
picker's own return-to-shelf list and the import preview.

One new finding took their place, below.

- ~~**A manager can deactivate their own account.**~~ — fixed in `0804f6e`.
  `update_account` now refuses `CANNOT_DEACTIVATE_SELF`, and `LAST_MANAGER`
  closes the longer route where two managers close each other. A closed manager
  does not count as cover. `/people` renders no button on your own row, on doc
  05 §2.5's argument that no button beats a disabled one.
- ~~The picker's "not enough" stepper starts at **0** and Report is enabled~~ —
  closed on the client in `de38c19` and on the server in `1c20424`, which adds
  `QTY_IS_ZERO`. Note that a test asserted the opposite and was *right when it
  was written*: with nothing on the phone pointing at the not-found tab,
  refusing here would have stranded a picker. `de38c19` changed the premise,
  and the rewritten test carries the old argument and why it stopped holding.
- ~~Being signed out never says why~~ — closed in `c9d6943`. Worth knowing how:
  `auth.signedOutElsewhere` had been written and translated months earlier and
  **nothing ever rendered it.** A string is not a state.
- ~~The picker app has no role gate~~ — half of this was already fixed and the
  entry did not say so: the sign-in form has always refused managers. What was
  open is that the form is not the only door — both apps share an origin in
  production, so a manager signed in at their desk arrives with a live cookie
  session and never sees it. The shell gates on role now (`c9d6943`).
- ~~There is no pluralisation~~ — closed in `4bffa1a`. The plural stays on the
  existing key and the singular is added as `key.one`, which made it additive:
  twelve entries rather than 450 renames. `{count}` is the variable that decides
  it. **The Georgian singulars repeat their base** — a noun after a numeral does
  not take the plural — and that is the one part of it a Georgian speaker still
  has to confirm, in the doc 02 §5.7 review that is already outstanding.
- ~~`FEBI~1234` is printed on three screens~~ — **five**, closed in `92c2aaf`.
  The two the entry missed were the picker's own `/return-to-shelf` list, which
  matters most of the lot, and the unfiled-barcode table's article column.

  The last two — the barcode import's preview, which reaches the screen through
  the plan rather than a model — closed in `c78d0c3`. **Split at the response
  boundary rather than in the plan**, because `fingerprint` is BR-37's guard
  that the plan being committed is the one approved and it is strongest over the
  normalised composite: `febi` and `FEBI ` are one product and must be one
  fingerprint.

  The guard against the next one is a test over the **whole serialised report**
  rather than field by field. A key printed where a part number belongs fails
  nothing — the app works, and a manager reads an identifier that exists neither
  in the file they uploaded nor in 1C.

### 3.8 Found on the way — two closed, two open

Four, all small, all independent of each other and of §3.0's list. **The first
two are closed** (backend `083e259`, 1 September 2026); the two below them are
not.

- ~~**`Rejection.boundTo` is dead.**~~ — removed. It reached further than this
  entry said: the dataclass and the serialiser, yes, but also the OpenAPI
  contract as a **required** field, the generated frontend types, a translated
  badge on the barcode screen and a column of the rejections CSV. Never set by
  anything, in any code path, and no test referenced it. The CSV column it
  filled was empty in every file anyone has ever downloaded, which is the whole
  of what changing that file's shape cost.

  **The contract is the part worth generalising, and doc 06 §4.5 now carries
  it.** A field nothing assigns is still a declaration, so `spectacular`
  published it as **required** and the generated types made it a guaranteed key
  — the server promised every consumer a value it never once sent. Nothing
  failed, because the contract matched the code exactly and the code was what
  was wrong. That is a class the generated pipeline cannot catch by
  construction.

- ~~**A lazy import that reads as a rule.**~~ — hoisted. **The cycle was not
  real**: `apps/picking/views.py` imports nothing from `apps.reports`, in either
  direction, and three other `apps.picking` modules were already imported at
  module scope in the same file. The entry asked whoever picked it up to check
  before hoisting; that is the check, and this is the answer.

- **Pre-existing lint, none of it from this work.** `apps/orders/services.py:16`
  fails `I001` import sorting, and `E501` fires in `seed_demo.py`,
  `test_manager_api.py`, `test_real_onec_client.py` and
  `test_renumbered_articles.py`. The frontend lint is clean and gated by CI; the
  backend's is neither.

- **Sign-in tells you whether a username exists.** The path distinguishes a
  deactivated account from a wrong password *before* checking the password, so
  the two answers differ for a name that exists and one that does not. Named in
  the code review as out of scope and never fixed. There has also been **no load
  testing** of any kind.

### 3.9 Buttons and inputs — done, 31 August 2026, and the question was wrong

**Measured, and the inference below was backwards.** `Button`'s `secondary`
ring was guessed to be *heavier* than it needed to be, on the reading that
`neutral-300` is the card-edge grey used on white. It measured **1.42:1** — the
same weight as the card edge, because a secondary button is not a line *on*
white, it *is* a white surface on the page. §2's own rule already said that
value was right.

The question was asked at the wrong altitude. All three control surfaces sat
between 1.42:1 and 1.48:1, and what binds them is not shade-matching against
neighbouring cards: it is **WCAG 1.4.11, which puts a 3:1 floor under the
boundary of an interactive component**, and which doc 05 §6 did not encode. The
focus ring is the tell — the one boundary specified separately, and the only one
that passed, at 4.49:1.

Closed by `--color-control-edge` (`#8a8a8a`, the lightest value clearing 3:1 on
all three grounds; `#8f8f8f` reaches only 2.97:1 on the picker's page and was
rejected on the measurement). `inputSurface`, `Button`'s `secondary` and
`SegmentedControl`'s track read it. **Card edges did not move** — a card is
decoration and 1.4.11 does not reach it, which is the same boundary the sweep in
§3.10 crossed from the other side. Doc 05 §6 now states both floors, so the next
control does not have to rediscover this.

The original text is kept below, because what it got wrong is the useful part.

---

**This was the next thing to do, and it was interrupted mid-request.** The
separator work above went `Table` → `Card` on the same principle each time —
*a line has to be visible against what it sits on* — and the same question has
not been asked of the two control surfaces.

> **The numbers below are inferred, not measured**, and that is the one way this
> section differs from §2's line-weight rule above it. §2's ratios were computed
> from the running app after the change. These were read out of class strings by
> grepping, because the request was interrupted before anything was loaded. Its
> author confirmed as much. **Measure first; do not treat "likely a shade
> heavier" as a finding.**
>
> **The card-edge sweep already over-reached once, into these exact files.**
> `160b846` moved `RenumberDialog`'s result row to the card-edge grey. It is a
> `<button>` inside a `Modal` — a control on white, which under §2's own rule is
> `neutral-200`, not the `neutral-300` a surface takes against the page.
> `c53cf66` walked it back. The author of that sweep was writing this warning in
> the same hour, and applied the card rule to two things that were not cards
> anyway: **the rule is about what the line sits on, and "it is in a list" is not
> the same question as "what is behind it".** `PersonDetail`'s row survived the
> same check — a `<li>` on the page's `neutral-50`, correctly 300.

- **`Button`'s `secondary` variant** is `ring-neutral-300` on white. That is the
  card-edge grey on a white ground, so it is likely a shade heavier than it
  needs to be, where the card edges were a shade too light. It is the same
  question with the opposite answer, which is why it needs measuring rather
  than assuming.
- **`Field` and `inputSurface`** are `ring-neutral-300 ring-inset`.
  `inputSurface` is in `shared/src/ui/surfaces.ts`, not in `Field.tsx`. An
  input's
  edge has to read as *enterable* rather than merely present, and it sits on
  white inside cards but on `neutral-50`/`neutral-100` when a form is on the
  page directly — the same two-grounds problem the cards had.
- **`SegmentedControl`** draws its own container ring plus dividers between
  segments, so it has three greys interacting in one control.

Measure before changing anything: load a screen, read the computed
`borderColor`/`boxShadow`, and compute the ratio **from the hex values**. The
`lab()` colours these render as break a naive `rgb()` parser and it silently
returns a plausible wrong number — that mistake was made twice in this work and
caught both times only because the result was obviously absurd.

### 3.10 The surfaces `Card` could not take, and one that must stay hand-rolled

`Card` collapsed seven shells into one and then stopped. **`Card`'s `as` takes
`div`, `article` and `section`**, and what is left includes `<li>`s — so those
stayed hand-rolled, and their borders were moved by hand in `160b846` to match
the rule in §2. They are correct today and correct **by coincidence**: nothing
holds them in step with `Card`, and the next change to the rule will not reach
them.

Widening `Card`'s `as` and folding in what then fits is the task.

**Re-derive the list rather than trusting a count.** It was handed to this
document as "eight — five picker, three manager", and a grep for
`rounded-[var(--radius-surface)] border` finds a different set: some of the hits
are error panels and loading skeletons that are not cards and should not become
one, and two of the named manager files draw at `--radius-control` instead and
do not appear at all. The number depends entirely on what counts as a card,
which is a judgement to make while looking rather than a figure to inherit.
Start from that grep in `picker/src` and `manager/src`.

**One of them is a different thing and must not be folded in at all.**
`manager/src/app/orders/page.tsx` draws a table row that expands to show its
positions, and `Table` deliberately does not model that (§3.4). It cannot become
a `Card` or a `Tr`. Its `border-neutral-200` has to be kept in step with `Tr`
by hand; there is a comment there saying so. Somebody sweeping "every hand-rolled
surface" would break the one screen that must stay one.

**The picker never had the row-rule defect at all**, which is worth knowing
before going to look for it: it has no `neutral-100` rules anywhere, because its
lists are separate cards with gaps rather than rows sharing a line. That is why
"do the picker the same way" became a card-edge change rather than a row-rule
one.

---

### 3.11 Target size, the two index pages, the ceiling and motion — done, 1 September 2026

Four items off a review of the running application rather than of the code.
None of them was on §3.0; all four are closed. **Motion is the smallest and is
written up in §2 rather than here** — there was no `prefers-reduced-motion`
anywhere, the animated surface turned out to be three things, and the entry
worth keeping is the one about *not* reaching for the usual reset. What each turned out to be is
below, and in two of the three the review's own guess was wrong.

**Target size.** The rule and the eight sites are §2's *And never write no
height either* and §3.6's fifth ban; the numbers live there rather than here.
Two things this cost that the entry did not predict: the review said "roughly
six" and the linter found **eight**, the two extra being the `AppShell` pair
that were passing on padding; and the fix needed a **new token** rather than
just a sweep, because one of the eight could not take `--control-h` without
breaking its pairing with a `Badge`. That is the third time in this document
that a count handed over in prose was short — §3.7 said three screens and meant
seven, §3.9 said a line weight and meant a contrast floor. **Re-derive; the
number in the sentence is a lead, not an inventory.**

**`/catalog` and `/issues`.** Both were a bare `<ul>` of two underlined links
while every other screen was on `Card`, and both files said so in their own
header comment — *"not a screen … exists only to catch a typed URL or a stale
bookmark."* That is a fair reason not to have built them and a bad reason to
leave them: somebody who lands there has already lost their way once, and two
links with no numbers tell them nothing about which door to open.

They are one component now, `components/HubIndex.tsx`, and **the entries are not
declared in it.** It filters `NAV` — the sidebar's own table, exported for
this — on an href prefix, so the icon, the label key and the badge beside a
destination are decided in exactly one place and a route added to the sidebar
appears on the matching index for free. Two lists would have drifted the way the
two index pages themselves did; they were identical twins and both were wrong in
the same way.

Three things found while building it, none of them in the review:

- **`NAV` carries a `built` flag** for a route that does not exist yet, and the
  first version of the index would have rendered one as a card linking to a
  404 — the exact failure that flag exists to prevent. The index **filters**
  those where the sidebar draws them as inert text, and that difference is
  deliberate: a sidebar is a map of the application and a missing screen is
  worth showing, an index is a chooser and a door that cannot open is not one of
  the choices.
- **`t()` takes `MessageKey`, not `string`**, which the compiler caught. Worth
  keeping: a title absent from `ka.json` renders as its own key, and this is a
  page nobody looks at often enough to notice that by eye.
- **`Card` takes no `className`**, so a hover cannot reach its background. The
  link owns the interaction and `Card` owns the surface — the affordance is the
  label's underline and a chevron — rather than an eighth hand-rolled card
  shell, which is what §3.10 above is entirely about.

The badge mapping moved to `lib/dashboard.ts` as `navBadges()` and the shell now
reads it too: the same four numbers appear on both surfaces, and a count that
disagreed with the sidebar one click away would be worse than no count. The
index is a **follower** — `poll: false` — because that module allows exactly one
observer with an interval and the shell around it is already that one.

**Zero new strings in either language.** The count is a number and the label
keys already existed, so this added nothing to the Georgian review doc 02 §5.7
still has outstanding. The `sr-only ", "` before the count is copied from the
sidebar verbatim, including its argument for punctuation over a word.

**The ceiling.** `AppShell` has had `min-w-[1280px]` since doc 05 §3.1 asked for
it, and **nothing ever said what happens above it** — `flex-1`, no cap, so the
answer was "everything, forever". On the 27-inch panel a warehouse office
actually buys, that hands the dashboard's `grid-cols-3` about 810 px per card to
hold a name and a badge. `<main>` is `max-w-[1600px]` now. Measured by rebuilding
the shell's box model at five widths, because `flex-1` and a `max-width`
composing correctly is a thing to check rather than assume:

```
window   main   content   3-col card   void right
 1280    1040     976        309           0
 1920    1600    1536        496          80
 2560    1600    1536        496         720
 3440    1600    1536        496        1600
```

**1600 is derived, not measured** — nobody here has a 4K panel to hold it
against — and it is written down that way for the same reason §3.9 is. At 1920,
the display this is actually used on, it takes 80 px off and is close enough to
a no-op that the change was safe to make blind.

**Left, not centred**, and the last row of that table is the cost: on a 3440 px
ultrawide, 1600 px sits empty to the right. `mx-auto` balances that and was
rejected because it makes the gutter between the navigation and the first column
a function of window width — the content drifts away from the sidebar as the
screen grows, and the sidebar is what every screen here is read from. A constant
32 px gutter is worth more than a symmetric margin. If this ever lands on an
ultrawide, `mx-auto` is the one-word reversal.

Print is untouched: a page is 794 px and the cap never binds.

---

## 4. Working in this repo

**Several sessions may be editing this tree at once.** Five were, on the night
this section was rewritten, and every item below is something that actually went
wrong rather than a precaution.

### A red result is not automatically a bug in your work

- **Stage explicit file paths.** `git add Frontend/` once swept somebody else's
  in-flight change into a commit of mine. Later the same night a plain `git add`
  of the two i18n files would have taken three `auth.*` keys belonging to
  another session into a commit, orphaned from the code that used them — caught
  only because that session checked what it had staged.

- **Explicit paths are not enough on their own — the index is shared, and so is
  the gap between `git add` and `git commit`.** Staging one named file and then
  committing it seconds later, another session's commit landed in between and
  carried the staged change away with it: `d1726c6` contains a paragraph of §2
  that its message does not mention, written by somebody else. Nothing was lost
  and nothing conflicted, but the reasoning for that paragraph went with the
  commit message that never ran.

  **`git add <paths> && git commit` does not close this**, which is the part
  worth knowing: naming paths bounds what *you* add, not what is already in the
  index when `commit` runs. Two things do close it, and both were tested in a
  scratch repository rather than assumed:

  - `git commit -m "…" -- <paths>` commits those paths and **leaves anything
    else staged exactly where it was** — the other session's change stayed in
    the index and went into its own commit afterwards, with its own message.

    **This is weaker than it reads, and it was overstated here for a while.**
    Path-scoping bounds *which files* the commit touches. It says nothing about
    another session's edits **inside** one of those files, because the commit
    takes the working-tree state of that path at commit time rather than the
    state you read. Demonstrated rather than reasoned: `1c2f3ed` is a
    README.md submodule note, scoped to that one path, and it carried a
    `Frontend tests | 217 → 232` line its author never wrote. It closes the
    cross-*file* window only.

    For a file two sessions are both inside, build the content you mean to
    commit and place it in the index with `git hash-object -w` plus
    `git update-index --cacheinfo` — **doc 06 §8 has the full recipe**. That
    never writes to the working tree, so the other session's edits do not leave
    disk even momentarily.

    **Neither closes the shared-index window**, and no technique on this page
    does: `git add` in one session and `git commit` in another can still mix
    work, which is how `d1726c6` swallowed a staged paragraph. The only version
    that does close it is a private index — `GIT_INDEX_FILE=$(mktemp)` with
    `git write-tree` and `git commit-tree` — which is worth the trouble only if
    it has bitten you. Short of that, `git diff --cached --stat` immediately
    before committing is the whole of the defence, and it is why that line
    below is not the afterthought it looks like.

- **You cannot infer who wrote an uncommitted change, and guessing is expensive.**
  Fifteen files sat in this tree on 1 September and were attributed to the wrong
  session for an entire evening — by me, in a handover to the user, twice —
  because their author's changes and another session's arrived in the same
  window and I had a live channel to only one of them. "The other session"
  quietly became one session. It was one `git log` away.

  Two things make this worse than it sounds. **Names are not stable**: one
  session reported itself as `itaapp-74 [3409b7]` early and `itaapp-86 [ce6a9e]`
  later — a different name *and* a different ref — so ruling out everyone
  currently listed does not rule out the author. And **file history is a bad
  proxy**: `theme.css` and this document are mostly one session's work by
  history, which made it the obvious guess and the wrong one.

  Ask. It costs one message and the answer is definitive: the author knew four
  files were missing from the list I sent, including a `prefers-reduced-motion`
  block nobody had mentioned. Nobody else could have known that.

  **If nobody claims it, that is a decision for the user rather than for a
  session.** Work from an ended session is never claimed, and it blocks everyone
  from staging those paths until somebody acts.

- **Reconstruct a shared file by building *up* from `HEAD`, never *down* from
  the working tree.** This is the one that actually took somebody's work, and
  the direction is the whole of it:

  | | Starting point | Default | An unnoticed hunk |
  |---|---|---|---|
  | Build **down** | the dirty working file, strip what you recognise | **keep** | rides along into your commit |
  | Build **up** | `git show HEAD:<path>`, re-apply your own hunks | **drop** | is missing from your own commit |

  Both fail. Only one of them fails at somebody else's expense. `37a79c2` was
  built down from a file holding three hunks of another session's work; two were
  not recognised and were committed. Worse than the attribution, one of them —
  an import of `navBadges` from `@/lib/dashboard` — resolved only against that
  session's **uncommitted** copy of `dashboard.ts`, so `HEAD` imported a symbol
  `HEAD` did not export and **a fresh clone would not typecheck**. It built here
  because the build reads the working tree. `c11358f` gives all three back.

  That is the invariant in the last section of this document — *every commit
  typechecks on its own* — failing for the first time in a way nothing on the
  machine could detect, because every check available runs against the tree and
  the tree was green.

- **Audit your own commits for the other sessions' vocabulary.** Grep the added
  lines of everything you have committed for terms only somebody else would
  write — a token name, a component, a rule, a class. `itaapp-d9` ran it across
  nineteen commits and found nothing; the same check across four found the leak
  above in the first one. It costs a minute and it is the only check here that
  looks *backwards*, at what already landed.

  **It has one false-positive mode:** documentation that discusses the work
  matches the same vocabulary as the work. `prefers-reduced-motion` hits this
  section, which cites it by name, and reads exactly like an escaped hunk until
  you look. Scope the grep to the paths the term belongs in, or check whether
  the hit is under `Docs/`.

- **And the dull one, which is not a race at all.** `git add -A` in a shared
  tree stages everybody's work, and it has come close twice. There is no window
  and no subtlety — it is a careless pathspec, and the guard is reading
  `git show --stat` *after* committing rather than trusting the add.

- **Every test you can run reads the working tree, so a green run says the
  *combination* works — not the branch.** `tsc`, `vitest` and `pytest` all
  compile and import what is on disk, uncommitted work included. That is why the
  unbuildable `HEAD` above survived three sessions running typechecks against
  it: each one was silently borrowing another session's uncommitted
  `navBadges` export.

  The only check that speaks to what a fresh clone gets is a **detached worktree
  at `HEAD`** with nobody's uncommitted work visible:

  ```bash
  git worktree add --detach /tmp/verify HEAD
  # junction or symlink Frontend/node_modules in, then typecheck there
  ```

  Two gotchas, both met the first time it was run. It needs `node_modules`
  linked in or nothing resolves. And it reports one `TS2304: Cannot find name
  'LayoutProps'` per Next app, which is **an artefact and not a defect** —
  `LayoutProps` is generated into `.next/types/routes.d.ts`, both tsconfigs
  `include` that path, and a fresh checkout has no `.next`. Account for those
  two and the run is meaningful; skip them and it produces a convincing false
  alarm.

  Run against `c11358f` this way, `HEAD` is type-clean across all three
  workspaces.
  - `git diff --cached --stat` immediately before committing, if you would
    rather look than change habit.

  And if a commit reports "no changes added" when you know you staged something,
  look at `HEAD` before staging it again — it is probably already in.

- **A failing typecheck may not be yours.** Types are regenerated from
  `openapi.yml`; a transient error can vanish on a re-run.

- **The backend suite used to collide, and no longer does.** Two sessions
  running `pytest` at once shared one on-disk SQLite database and produced
  hundreds of errors that were not regressions — 781 in one run, 314 in another
  — and the damage outlived the collision, because the wedged file was still
  there for the next run to open. `237ffe4` names the test database per process,
  so a run never opens a file another run left behind, and sweeps the `-wal` and
  `-shm` that Django does not remove with it. `--reuse-db` went with it: with a
  per-process name there was nothing to reuse, and the flag would have sat there
  claiming a behaviour it no longer had.

  It is recorded because **the symptom was convincing** — a suite that had been
  green all evening reporting hundreds of failures across unrelated files. Two
  sessions each spent time looking for a regression that was not there. If you
  ever see that shape again, look for a second runner before you look for a bug.

  **Do not reach for `:memory:` to make locking errors go away.** The suite
  already refuses it: `test_the_test_database_is_a_real_file_not_memory`
  (`tests/test_concurrency.py`) asserts the test database is a file, and both
  `pyproject.toml` and that module's docstring explain why — in-memory SQLite
  does not reproduce the locking behaviour BR-01 and BR-40 are argued on. Worth
  knowing as a *guard that exists* rather than a danger to be warned about: two
  sessions independently reasoned their way to "it would pass while testing
  nothing" before either opened the file and found the assertion already there.

- **A dev server started by hand does not pick up code edits.** One session
  served pre-fix code for hours. Anything verified through a running app should
  be re-checked after a restart — and check for strays: two `manage.py
  runserver 8000` processes were alive at once, one serving nothing. A running
  server also holds `Backend/.venv` open, which is what blocks the submodule
  conversion in doc 06 §8.

### When more than one session is writing

- **One writer per document.** This section, §2's offline rule and §3.10 came
  from four sessions and were written by one, after each was asked what it held
  and what it had found. The alternative is two sessions rewriting the same
  paragraph from different halves of the truth.

- **Verify a relayed fact against the tree before it ships.** Three wrong facts
  reached this document's draft through other sessions in one hour: a commit
  attributed to the wrong author on an inference, and twice the claim that
  `:memory:` would produce a false green. All three were caught by opening the
  file. None would have been caught by asking again.

### Commits

Every commit here typechecks on its own **except `0804f6e`**, which references
a translation key it did not stage — `MessageKey` is `keyof typeof ka`, so the
type caught it one commit late, and `8f552c6` repairs it. The invariant is worth
keeping and it is what forced `Button`'s API change and its fifty-nine call sites
into one commit; it is recorded as broken once rather than quietly rewritten,
because the branch is shared and history other sessions have fetched is not
one session's to reshape.
