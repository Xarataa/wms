# WMS: data model (Django ORM)

**Revision 3** · 25 August 2026
**Derives from:** [`01-business-process.md`](01-business-process.md) Revision 7 ·
[`02-technical-specification.md`](02-technical-specification.md) Revision 2

Every model cites the business rules it implements. **Where a rule can be enforced by a
database constraint, it is.** Service code is the second check, not the first.

> **Revision 2 replaces hand-written SQLite DDL with Django models**, because Django generates
> the schema from models and hand-written DDL would drift the moment anyone ran a migration.
> Three enforcement mechanisms changed as a result, and [section 2](#2-what-django-changes)
> states each one honestly.

---

## 1. Database configuration

Configuration lives in `config/settings/base.py`, and
[document 02, section 3.1](02-technical-specification.md#31-django-51-is-a-hard-minimum)
explains why each option is there:

```python
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": env.path("DATABASE_PATH", BASE_DIR / "wms.sqlite3"),
        "OPTIONS": {
            "transaction_mode": "IMMEDIATE",   # Django 5.1+. Not optional.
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
USE_TZ = True
TIME_ZONE = "Asia/Tbilisi"
```

### Conventions

| Convention | Rule |
|---|---|
| Primary keys | `BigAutoField`, except `Article` and `Barcode`, which use their natural business key. For `Article` that key is **brand and article together** (`BR-90`) |
| Timestamps | `DateTimeField`. Django stores UTC because `USE_TZ = True` |
| Money | `DecimalField(max_digits=14, decimal_places=4)`. **Never `FloatField`** |
| Enumerations | `models.TextChoices` plus a `CheckConstraint`, so the database rejects an invalid value |
| Soft delete | Only where the audit trail needs the row: users and orders |
| Constraint names | `uniq_*` and `ck_*`, spelled out, because they appear in `IntegrityError` messages that service code matches on |

**Django 5.1 renamed `CheckConstraint.check` to `condition`.** Every example below uses
`condition=`, which is correct for the minimum supported version.

---

## 2. What Django changes

Three things the previous revision enforced in SQLite work differently here. Each is a real
trade, not a detail.

| Previously | Under Django | Consequence |
|---|---|---|
| `STRICT` tables enforced column types | **Not available.** Django's schema editor rebuilds SQLite tables during many migrations and would not preserve the keyword | The database does not enforce types. Compensate with a `CheckConstraint` on every enumerated field and `full_clean()` in services. PostgreSQL restores real enforcement |
| FTS5 full-text search over Georgian names | **Dropped for now.** FTS5 needs raw SQL and triggers that migrations can disturb | Use `icontains`, which is fine across a few thousand products. PostgreSQL full-text search comes with the move |
| Triggers made `audit_log` append-only | **Model-level enforcement.** A table rebuild can drop triggers attached to it | Override `save()` and `delete()` on `AuditLog`. A database rule returns after the PostgreSQL move |

Everything else, including the partial unique index that carries `BR-02`, works identically on
both databases.

---

## 3. Model map

```
User ──< Shift
 │  ├──< Position.holder
 │  ├──< Scan.user
 │  ├──< Discrepancy.reported_by
 │  └──< FlawedItem.reported_by

Article ──< Barcode            key = brand ~ article  (BR-90)
   │     ├──< Position.article
   │     ├──< FlawedItem.article
   │     └──< GoodReturn.article

Order ──< Position ──< Scan
   │          └──< Discrepancy
   └──< ReturnToShelfTask

OutboxEvent     WMS → 1C, sent by the WMS
InboxEvent      1C → WMS, idempotency
AuditLog        append-only
Notification · PushSubscription · BarcodeImport
```

---

## 4. accounts

### `User` — `BR-14`, `BR-54`, `BR-67`, `BR-86`

```python
class Role(models.TextChoices):
    PICKER  = "picker",  "Picker"
    MANAGER = "manager", "Manager"

class Team(models.TextChoices):
    OILS  = "oils",  "ზეთები"
    PARTS = "parts", "ნაწილები"

class User(AbstractUser):
    role = models.CharField(max_length=16, choices=Role.choices)
    team = models.CharField(max_length=16, choices=Team.choices, null=True, blank=True)
    current_session_key = models.CharField(max_length=40, null=True, blank=True)  # BR-54

    class Meta:
        constraints = [
            # BR-14: a picker has exactly one team; a manager has none.
            models.CheckConstraint(
                condition=(
                    Q(role="picker",  team__isnull=False) |
                    Q(role="manager", team__isnull=True)
                ),
                name="ck_user_team_matches_role",
            ),
        ]
        indexes = [models.Index(fields=["role", "is_active"])]
```

Two roles only, with **no administrator tier** (`BR-67`). `AbstractUser.is_active` carries
`BR-86`: accounts are deactivated, never deleted, so the audit trail can always resolve a name.

`current_session_key` implements `BR-54`. Sign-in deletes the session it names before creating
a new one, which signs the previous device out immediately.

### `Shift` — `BR-04`, `BR-70`

```python
class Shift(models.Model):
    user           = models.ForeignKey(User, on_delete=models.PROTECT, related_name="shifts")
    clocked_in_at  = models.DateTimeField()
    clocked_out_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user"], condition=Q(clocked_out_at__isnull=True),
                name="uniq_one_open_shift_per_user",
            ),
            models.CheckConstraint(
                condition=Q(clocked_out_at__isnull=True) | Q(clocked_out_at__gte=F("clocked_in_at")),
                name="ck_shift_out_after_in",
            ),
        ]
        indexes = [models.Index(fields=["user", "clocked_in_at"])]
```

**An open shift row is the clocked-in state.** The `IsClockedIn` permission tests for one,
which is `BR-70`. `BR-04` blocks clock-out while a pending position exists, checked in the
service.

---

## 5. catalog

### `Article` — `BR-12`, `BR-36`, `BR-59`, `BR-60`, `BR-90`, `BR-91`

```python
class Department(models.TextChoices):
    OILS  = "oils",  "ზეთები"
    PARTS = "parts", "ნაწილები"
    BOTH  = "both",  "ორივე"

KEY_SEPARATOR = "~"            # BR-90. Forbidden inside brand and article; see below.

def product_key(brand: str, article: str) -> str:
    # BR-90: the pair, in one string, so it can be a single-column key.
    return f"{brand}{KEY_SEPARATOR}{article}"

class Article(models.Model):
    key        = models.CharField(max_length=192, primary_key=True)  # BR-90: "JAPKO~1234"
    brand      = models.CharField(max_length=64)                     # BR-91, upper-cased
    article    = models.CharField(max_length=64)                     # 1C არტიკული — NOT unique
    name       = models.CharField(max_length=512)
    unit       = models.CharField(max_length=16, default="ცალი")
    department = models.CharField(max_length=16, choices=Department.choices,
                                  default=Department.PARTS)          # BR-36
    department_reviewed = models.BooleanField(default=False)         # BR-36
    unit_price = models.DecimalField(max_digits=14, decimal_places=4, null=True)
    is_discontinued = models.BooleanField(default=False)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    updated_at    = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(department__in=["oils", "parts", "both"]),
                name="ck_article_department",
            ),
            # BR-90: the real business key. The primary key is derived from
            # it, so this is belt and braces — but it is the constraint that
            # catches a separator collision, which the primary key alone
            # cannot tell apart from a genuine repeat.
            models.UniqueConstraint(fields=["brand", "article"],
                                    name="uniq_article_brand_article"),
            models.CheckConstraint(
                condition=~Q(brand__contains="~") & ~Q(article__contains="~"),
                name="ck_article_key_separator",
            ),
        ]
        indexes = [
            models.Index(fields=["department"], name="ix_article_department"),
            # BR-91: "how many products share this article" is asked on every
            # incoming order line, so it must not scan.
            models.Index(fields=["article"], name="ix_article_number"),
            models.Index(fields=["department_reviewed"],
                         condition=Q(department_reviewed=False),
                         name="ix_article_unreviewed"),
        ]
```

**The primary key is the brand and the article together, in one string.** `BR-90` says a
product is that pair, and making the pair the key is what keeps `BR-60` structural: there is
no name key to join on, so matching an order line by product name is impossible rather than
merely discouraged.

**Why one derived column rather than a composite primary key.** Django 5.2 has
`CompositePrimaryKey`, and **a foreign key cannot point at one**. Five models point at this
table — `Barcode`, `Position`, `Scan`, `FlawedItem`, `GoodReturn` — so a composite key would
have meant carrying `(brand, article)` through every one of them by hand, with nothing in the
database behind it. A `BigAutoField` plus a unique constraint on the pair was the other
candidate; it was rejected because it makes the key a number nobody can read, moves every
manager URL from `/articles/151776` to `/articles/42`, and takes the business key out of the
audit log — where a row reading `JAPKO~1234` is the difference between a trail and a puzzle.

**The separator is `~`, and it is forbidden in both halves** by a check constraint rather than
trusted. Two reasons for that character in particular. It is **unreserved in RFC 3986**, so the
key drops into a URL path as `/manager/articles/JAPKO~1234` with no encoding and no
`%7C` in a manager's address bar. And it does not occur in part numbers: articles arrive from
1C as opaque strings and do contain spaces and hyphens (`DEH L5 100 10B13`, `FOF-10091`),
which rules out the obvious separators, but a tilde in a brand or a part number is not a thing.

"Not a thing" is not "cannot happen", so it is checked rather than assumed — a collision here
would silently merge two products, the exact failure `BR-90` exists to prevent. The unique
constraint on `(brand, article)` is the second net: it distinguishes a separator collision from
a genuine repeat, which the primary key by itself cannot.

**`article` is indexed and deliberately not unique.** `BR-91`’s first question on every
incoming order line is *how many products carry this article*: one, and the line resolves
without the name ever being read; more than one, and the brand decides. That runs per line,
so the index is not optional.

`department` defaults to `parts` with `department_reviewed = False` (`BR-36`), which feeds the
manager's unreviewed list. **The default is a placeholder, not an assertion.** That review list
is what stops an oil product reaching the parts team unchallenged.

**Search** uses `Q(name__icontains=q) | Q(article__icontains=q) | Q(brand__icontains=q)`.
That scans, but a few thousand rows scan in under a millisecond. PostgreSQL full-text search
replaces it after the move.

### `Barcode` — `BR-37`, `BR-69`, `BR-80`

```python
class Barcode(models.Model):
    barcode     = models.CharField(max_length=64, primary_key=True)   # BR-80
    article     = models.ForeignKey(Article, on_delete=models.CASCADE, related_name="barcodes")
    multiplier  = models.PositiveIntegerField()
    is_internal = models.BooleanField(default=False)                  # BR-69: WMS-<brand>-<article>-<pack>
    import_ref  = models.ForeignKey("BarcodeImport", on_delete=models.SET_NULL, null=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(multiplier__gte=1), name="ck_barcode_multiplier"),
            # One pack size per article: a product cannot have two different 12-packs,
            # which would make a spreadsheet typo ambiguous instead of rejected.
            models.UniqueConstraint(fields=["article", "multiplier"],
                                    name="uniq_barcode_article_multiplier"),
        ]
```

**`barcode` as the primary key makes `BR-80` impossible to violate.** One barcode can never map
to two products, because the second insert collides. That is also what keeps two brands
sharing an article apart in the catalogue without anybody looking for them: the two boxes
carry different codes, and a code claimed twice is reported with the product already
holding it (`BR-80`).

Scan resolution is one primary-key lookup:

```python
Barcode.objects.select_related("article").get(pk=scanned_code)
```

### `BarcodeImport` — `BR-37`

```python
class BarcodeImport(models.Model):
    filename      = models.CharField(max_length=255)
    imported_by   = models.ForeignKey(User, on_delete=models.PROTECT)
    imported_at   = models.DateTimeField(auto_now_add=True)
    rows_total    = models.IntegerField()
    rows_inserted = models.IntegerField()
    rows_updated  = models.IntegerField()
    rows_rejected = models.IntegerField()
    report        = models.JSONField()      # per-row rejections with reasons
```

**Import is all-or-nothing per file.** Validate every row first; if anything fails, reject the
file and return a downloadable report. A half-applied barcode catalog is worse than none,
because the failure appears at the shelf with a picker standing there.

---

## 6. orders

### `Order` — `BR-07`, `BR-08`, `BR-10`, `BR-68`, `BR-74`, `BR-77`

```python
class Order(models.Model):
    doc_year      = models.IntegerField()                     # BR-68
    doc_number    = models.CharField(max_length=32)           # BR-68: resets yearly
    external_guid = models.CharField(max_length=64, null=True, unique=True)

    customer_code = models.CharField(max_length=64, null=True)
    customer_name = models.CharField(max_length=255)          # BR-38: shown to pickers
    channel       = models.CharField(max_length=16, choices=Channel.choices)
    driver_name   = models.CharField(max_length=255, null=True, blank=True)
    sales_agent   = models.CharField(max_length=255, null=True, blank=True)
    order_comment = models.TextField(null=True, blank=True)   # BR-41: displayed, never parsed

    order_date    = models.DateField()
    business_date = models.DateField()                        # BR-50: Tbilisi calendar day
    group_key     = models.CharField(max_length=128, null=True, db_index=True)  # BR-10/BR-11

    priority = models.CharField(max_length=16, choices=Priority.choices,
                                default=Priority.NORMAL)      # BR-08
    status   = models.CharField(max_length=16, choices=OrderStatus.choices,
                                default=OrderStatus.ACTIVE)
    assigned_to = models.ForeignKey(User, null=True, blank=True,
                                    on_delete=models.SET_NULL)  # BR-74
    assigned_at = models.DateTimeField(null=True, blank=True)

    received_at       = models.DateTimeField()
    completed_at      = models.DateTimeField(null=True, blank=True)
    last_1c_update_at = models.DateTimeField(null=True, blank=True)
    is_deleted        = models.BooleanField(default=False)      # BR-63
    deleted_at        = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            # BR-68: doc_number alone repeats every year.
            models.UniqueConstraint(fields=["doc_year", "doc_number"],
                                    name="uniq_order_year_number"),
            # BR-07: a distributor order names a driver.
            models.CheckConstraint(
                condition=Q(channel="shop") | Q(channel="distributor", driver_name__isnull=False),
                name="ck_order_distributor_has_driver",
            ),
        ]
        indexes = [
            models.Index(fields=["status"], condition=Q(is_deleted=False),
                         name="ix_order_active"),
            models.Index(fields=["priority", "received_at"], name="ix_order_sort"),  # BR-71
        ]
```

**`business_date` is computed once at intake and stored.** Deriving it later from a UTC
timestamp puts an order placed at 02:00 Tbilisi into the previous day and breaks `BR-50`
grouping.

**`group_key`** carries `BR-10` and `BR-11`. For distributor orders it is
`f"{customer_code}|{business_date}"`; for shop orders it stays `None`, which is exactly why
shop orders never group (`BR-09`). Grouping affects display only. Each order keeps its own row,
its own completion, and its own outbound event.

**`is_deleted`** rather than a hard delete, because `BR-63` deletion still creates
return-to-shelf tasks that reference the order.

### `Position` — `BR-01`, `BR-02`, `BR-40`, `BR-42`, `BR-45`

The most important model in the system.

```python
class PositionStatus(models.TextChoices):
    VACANT            = "vacant",            "Vacant"
    PENDING           = "pending",           "Pending"
    COMPLETED         = "completed",         "Completed"
    BLOCKED_NOT_FOUND = "blocked_not_found", "Blocked: not found"
    BLOCKED_SHORT     = "blocked_short",     "Blocked: insufficient"
    RETURN_TO_SHELF   = "return_to_shelf",   "Return to shelf"
    RETURNED          = "returned",          "Returned"

class Position(models.Model):
    order      = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="positions")
    article    = models.ForeignKey(Article, on_delete=models.PROTECT)
    line_name  = models.CharField(max_length=512)      # 1C name at intake, display only
    department = models.CharField(max_length=16, choices=Department.choices)

    qty_required = models.PositiveIntegerField()
    qty_picked   = models.PositiveIntegerField(default=0)

    status = models.CharField(max_length=24, choices=PositionStatus.choices,
                              default=PositionStatus.VACANT)
    holder     = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="held_positions")
    claimed_at   = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    # BR-42: price snapshot at intake. Later 1C changes never alter an issued report.
    unit_price_gross = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    discount         = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    amount_net       = models.DecimalField(max_digits=14, decimal_places=4, default=0)

    class Meta:
        constraints = [
            # BR-45: one product per order — and `article` is a foreign key
            # to the product, whose key is brand and article together (BR-90),
            # so this constraint now permits JAPKO 1234 and FEBI 1234 on one
            # order and still refuses the same product twice.
            # A duplicate in a payload fails loudly
            # instead of producing an ambiguous diff.
            models.UniqueConstraint(fields=["order", "article"],
                                    name="uniq_position_order_article"),

            # BR-02: one pending position per picker. Enforced by the database.
            models.UniqueConstraint(fields=["holder"], condition=Q(status="pending"),
                                    name="uniq_one_pending_position_per_picker"),

            # BR-40: over-picking cannot be persisted, even by a defective service.
            models.CheckConstraint(condition=Q(qty_picked__lte=F("qty_required")),
                                   name="ck_position_not_overpicked"),

            models.CheckConstraint(condition=Q(qty_required__gt=0),
                                   name="ck_position_qty_required_positive"),

            models.CheckConstraint(
                condition=~Q(status="pending") | Q(holder__isnull=False),
                name="ck_position_pending_has_holder",
            ),
        ]
        indexes = [
            models.Index(fields=["department", "status"], condition=Q(status="vacant"),
                         name="ix_position_queue"),
            models.Index(fields=["holder"], name="ix_position_holder"),
        ]
```

Four rules are structural here:

| Rule | Mechanism |
|---|---|
| **BR-02** one pending position per picker | partial `UniqueConstraint` |
| **BR-45** one product per order | `UniqueConstraint(order, article)` — `article` is the product FK (`BR-90`) |
| **BR-40** never over-picked | `CheckConstraint(qty_picked <= qty_required)` |
| **BR-01** claimed exactly once | conditional `UPDATE`, rows-affected count. See [section 10](#10-worked-operations) |

`department` is **copied onto the position at intake**. Reclassifying a product later must not
silently move work already sitting in a queue.

### `Scan` — `BR-03`, `BR-31`, `BR-39`, `BR-72`, `BR-75`

```python
class Scan(models.Model):
    position    = models.ForeignKey(Position, on_delete=models.CASCADE, related_name="scans")
    user        = models.ForeignKey(User, on_delete=models.PROTECT)
    barcode     = models.CharField(max_length=64)
    multiplier  = models.PositiveIntegerField()      # BR-39: as applied
    qty_after   = models.PositiveIntegerField()
    client_uuid = models.UUIDField(unique=True)      # idempotent retry
    scanned_at  = models.DateTimeField(auto_now_add=True)
    voided_at   = models.DateTimeField(null=True, blank=True)     # BR-75
    voided_reason = models.CharField(max_length=32, null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["position"]),
            models.Index(fields=["user", "scanned_at"]),
        ]
```

**Scans are never deleted.** `BR-75` voiding sets `voided_at` and resets `Position.qty_picked`
to zero. The attempt stays in the record, because "the picker scanned five and then reported a
shortage" is exactly what a manager needs to reconstruct later.

`client_uuid` being unique makes retries safe. A scan whose response was lost cannot count
twice when the client retries.

`multiplier` is stored **as applied**. Correcting the catalog afterward leaves history showing
what actually happened.

---

## 7. picking exceptions

### `Discrepancy` — `BR-15` to `BR-18`, `BR-76`, `BR-16`, `BR-87`

```python
class Discrepancy(models.Model):
    position = models.ForeignKey(Position, on_delete=models.CASCADE)
    order    = models.ForeignKey(Order, on_delete=models.CASCADE)
    type     = models.CharField(max_length=24, choices=DiscrepancyType.choices)

    reported_by  = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    reported_at  = models.DateTimeField(auto_now_add=True)
    qty_required = models.PositiveIntegerField()
    qty_found    = models.PositiveIntegerField(default=0)

    status          = models.CharField(max_length=16, choices=DiscrepancyStatus.choices,
                                       default=DiscrepancyStatus.OPEN)
    manager_comment = models.TextField(null=True, blank=True)
    forwarded_at    = models.DateTimeField(null=True, blank=True)
    forwarded_by    = models.ForeignKey(User, null=True, on_delete=models.SET_NULL,
                                        related_name="+")
    forward_count   = models.PositiveIntegerField(default=0)      # BR-87
    resolved_at        = models.DateTimeField(null=True, blank=True)
    resolved_by_source = models.CharField(max_length=16, null=True, blank=True)

    class Meta:
        constraints = [
            # BR-16: forwarding requires a comment.
            models.CheckConstraint(
                condition=~Q(status="forwarded") | Q(manager_comment__isnull=False),
                name="ck_discrepancy_forwarded_has_comment",
            ),
        ]
        indexes = [
            models.Index(fields=["type", "status"], name="ix_discrepancy_queue"),
        ]
```

`type` drives the **two separate manager pages** the business asked for. `BR-17` auto-resolution
sets `resolved_by_source = "1c_update"` when the matching order update arrives.

Forwarding creates an `OutboxEvent` **inside the same transaction** that sets
`status = "forwarded"` (`BR-16`). Either both happen or neither does, so a discrepancy can
never read as forwarded while 1C was never told. `forward_count` increments on each forward and
feeds the idempotency key, so forwarding again after an edited comment produces a distinct
event instead of a silent duplicate (`BR-87`).

### `ReturnToShelfTask` — `BR-19`, `BR-49`

```python
class ReturnToShelfTask(models.Model):
    order     = models.ForeignKey(Order, on_delete=models.CASCADE)
    position  = models.ForeignKey(Position, null=True, on_delete=models.SET_NULL)
    article   = models.ForeignKey(Article, on_delete=models.PROTECT)
    item_name = models.CharField(max_length=512)
    qty       = models.PositiveIntegerField()
    reason    = models.CharField(max_length=24, choices=ReturnReason.choices)
    status    = models.CharField(max_length=16, default="pending")
    created_at  = models.DateTimeField(auto_now_add=True)
    returned_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    returned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["status"], condition=Q(status="pending"),
                                name="ix_rts_pending")]
```

**No department field and no team filter**, because `BR-49` opens these to any picker.

`reason` carries six values, and **membership of the first group is a business rule, not a
label**:

| Reason | Raised by | Credits 1C when shelved |
|---|---|---|
| `good_return` | A customer hands a sellable unit back (`BR-26`) | **Yes** |
| `not_flawed_return` | A manager clears a flawed **customer return** (`BR-93`) | **Yes** |
| `not_flawed_shelf` | A manager clears a flawed **shelf-found** report (`BR-93`) | No |
| `line_removed` · `qty_reduced` · `order_deleted` | 1C changes an order already picked | No |

The last four units never left 1C's ledger, so crediting them would invent stock. The split
between the two `not_flawed` values exists only to carry that decision: the source is known
where the manager decides and not where the shelving is recorded, and there is **no foreign key
from this table to `FlawedItem`** — `returns` imports `picking.models`, so a link the other way
would close a cycle. The audit log carries `flawedItem` on the task's `created` entry instead.

---

## 8. returns

### `FlawedItem` — `BR-29`, `BR-30`, `BR-56`, `BR-79`

```python
class FlawedItem(models.Model):
    article   = models.ForeignKey(Article, on_delete=models.PROTECT)
    item_name = models.CharField(max_length=512)
    source    = models.CharField(max_length=24, choices=FlawedSource.choices)  # BR-30
    qty       = models.PositiveIntegerField(default=1)

    reason     = models.TextField()                                   # BR-29
    photo      = models.ImageField(upload_to="photos/%Y/%m/", null=True)  # BR-29
    photo_deleted_at = models.DateTimeField(null=True, blank=True)    # BR-79

    reported_by = models.ForeignKey(User, on_delete=models.PROTECT)
    reported_at = models.DateTimeField(auto_now_add=True)

    status          = models.CharField(max_length=16, default="recorded")
    manager_comment = models.TextField(null=True, blank=True)
    written_off_at  = models.DateTimeField(null=True, blank=True)
    written_off_by  = models.ForeignKey(User, null=True, on_delete=models.SET_NULL,
                                        related_name="+")

    class Meta:
        constraints = [
            # BR-56: a write-off carries the manager's comment.
            models.CheckConstraint(
                condition=~Q(status="written_off") | Q(manager_comment__isnull=False),
                name="ck_flawed_writeoff_has_comment",
            ),
        ]
```

`source` carries the `BR-30` distinction that decides whether stock is affected. A
**`shelf_found`** unit counted as sellable, so its write-off is signaled to 1C. A
**`customer_return`** unit left stock when it sold, so nothing is deducted.

The purge command (`BR-79`) deletes the file, clears `photo`, and stamps `photo_deleted_at`.
**The record outlives the photo.**

### `GoodReturn` — `BR-25`, `BR-26`

```python
class GoodReturn(models.Model):
    article       = models.ForeignKey(Article, on_delete=models.PROTECT)
    item_name     = models.CharField(max_length=512)
    qty           = models.PositiveIntegerField(default=1)
    user          = models.ForeignKey(User, on_delete=models.PROTECT)
    scanned_at    = models.DateTimeField(auto_now_add=True)
    customer_name = models.CharField(max_length=255, null=True, blank=True)
    notes         = models.TextField(null=True, blank=True)
```

No order reference is required (`BR-25`).

---

## 9. integration, notifications, audit

### `InboxEvent` — `BR-64`

```python
class InboxEvent(models.Model):
    idempotency_key = models.CharField(max_length=128, primary_key=True)
    event_type   = models.CharField(max_length=48)
    payload      = models.JSONField()
    received_at  = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    error        = models.TextField(null=True, blank=True)
```

The webhook handler inserts first. A duplicate key means 1C is replaying, so answer `200` and
do nothing. **The raw payload is stored before processing**, which makes a parsing bug
diagnosable and replayable instead of lost.

### `OutboxEvent` — `BR-62`, `BR-64`, `BR-73`

```python
class OutboxEventType(models.TextChoices):
    ORDER_COMPLETED       = "order_completed"
    STOCK_RETURN_GOOD     = "stock_return_good"
    STOCK_WRITE_OFF       = "stock_write_off"
    DISCREPANCY_FORWARDED = "discrepancy_forwarded"      # BR-16

class OutboxEvent(models.Model):
    event_type      = models.CharField(max_length=32, choices=OutboxEventType.choices)
    idempotency_key = models.CharField(max_length=128, unique=True)
    payload         = models.JSONField()   # quantities in INDIVIDUAL UNITS — BR-58
    created_at      = models.DateTimeField(auto_now_add=True)
    delivered_at    = models.DateTimeField(null=True, blank=True)
    attempts        = models.PositiveIntegerField(default=0)
    last_error      = models.TextField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["created_at"], condition=Q(delivered_at__isnull=True),
                                name="ix_outbox_pending")]
```

The WMS **sends these to 1C** (`BR-62`, `manage.py sync_1c`), 100 at a time, oldest first,
and marks `delivered_at` for the ids 1C accepts. `attempts`, `last_error` and
`last_attempt_at` on the head of the queue space the retries. Events survive 1C being
unavailable, and `flag_stalled_outbox` raises a manager alert when anything sits undelivered
for 30 minutes.

**`BR-58` is a property of what goes into `payload`.** Pack multipliers are expanded before the
event is written, so a box can never cross the boundary.

### `Notification` — `BR-35`, `BR-53`, `BR-76`

```python
class Notification(models.Model):
    user       = models.ForeignKey(User, on_delete=models.CASCADE)
    type       = models.CharField(max_length=32, choices=NotificationType.choices)
    title      = models.CharField(max_length=255)
    body       = models.TextField()
    order      = models.ForeignKey(Order, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at    = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["user", "created_at"],
                                condition=Q(read_at__isnull=True),
                                name="ix_notification_unread")]
```

Fan-out targets **clocked-in** pickers on the affected team (`BR-53`) and both managers for
discrepancy types (`BR-76`).

### `AuditLog` — `BR-31`

```python
class AuditLog(models.Model):
    entity_type = models.CharField(max_length=48)
    entity_id   = models.CharField(max_length=64)
    action      = models.CharField(max_length=48)
    actor       = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    at          = models.DateTimeField(auto_now_add=True)
    detail      = models.JSONField(null=True)

    class Meta:
        indexes = [
            models.Index(fields=["entity_type", "entity_id", "at"]),
            models.Index(fields=["actor", "at"]),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise RuntimeError("AuditLog is append-only")     # BR-31
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditLog is append-only")         # BR-31
```

Written **inside the same transaction** as the change it records, so a rollback takes the audit
row with it.

This is weaker than the SQLite trigger it replaces, because `queryset.update()` and
`queryset.delete()` bypass model methods. Service code must never touch this table through a
queryset. A database-level rule returns with PostgreSQL.

---

## 10. Worked operations

### Claim a position — `BR-01`, `BR-02`, `BR-12`, `BR-13`

```python
def claim_position(user: User, position_id: int) -> Position:
    now = timezone.now()
    with transaction.atomic():
        updated = (Position.objects
            .filter(id=position_id, status=PositionStatus.VACANT,
                    department__in=[user.team, Department.BOTH],        # BR-12
                    order__is_deleted=False)
            .filter(Q(order__assigned_to__isnull=True) |
                    Q(order__assigned_to=user))                          # BR-13
            .update(status=PositionStatus.PENDING, holder=user, claimed_at=now))

        if updated == 0:
            raise WmsError("POSITION_ALREADY_HELD", ...)   # or wrong department / assigned
        ...
```

`IntegrityError` on `uniq_one_pending_position_per_picker` maps to
`409 PICKER_ALREADY_HOLDING` (`BR-02`).

**Never `select_for_update()`** — it is a no-op on SQLite, and the resulting bug would appear
only after the PostgreSQL move.

### Record a scan — `BR-03`, `BR-39`, `BR-40`

```python
with transaction.atomic():                 # IMMEDIATE takes the write lock at once
    try:
        code = Barcode.objects.select_related("article").get(pk=scanned)
    except Barcode.DoesNotExist:
        raise WmsError("UNKNOWN_BARCODE")                    # 422

    pos = Position.objects.select_related("order").get(pk=position_id)

    if pos.holder_id != user.id:
        raise WmsError("NOT_HOLDER")                         # 403
    if code.article_id != pos.article_id:                    # BR-90: this is
        raise WmsError("WRONG_PRODUCT")                      # the product key,
                                                             # so JAPKO~1234 and
                                                             # FEBI~1234 differ.
                                                             # 409, red flash

    new_qty = pos.qty_picked + code.multiplier
    if new_qty > pos.qty_required:                           # BR-40
        raise WmsError("OVER_QUANTITY", excess=new_qty - pos.qty_required)

    Scan.objects.create(position=pos, user=user, barcode=code.pk,
                        multiplier=code.multiplier, qty_after=new_qty,
                        client_uuid=client_uuid)

    pos.qty_picked = new_qty
    if new_qty == pos.qty_required:
        pos.status, pos.holder, pos.completed_at = PositionStatus.COMPLETED, None, timezone.now()
    pos.save(update_fields=["qty_picked", "status", "holder", "completed_at"])

    if pos.order.positions.exclude(status=PositionStatus.COMPLETED).count() == 0:
        complete_order(pos.order)          # BR-05, BR-48 → OutboxEvent in individual units
```

Clearing `holder` on completion is what releases the `BR-02` lock.

### The picker's order list — `BR-47`, `BR-71`, `BR-77`

```python
mine = Q(positions__department__in=[user.team, Department.BOTH])

qs = (Order.objects
      .filter(is_deleted=False, status=status)
      .annotate(
          my_total=Count("positions", filter=mine),
          my_done=Count("positions", filter=mine & Q(positions__status="completed")),
          other_dept=Count("positions", filter=~mine))
      .filter(my_total__gt=0)                                   # BR-77
      .order_by(Case(When(priority="urgent", then=0),
                     When(priority="high",   then=1),
                     default=2), "received_at"))                # BR-71
```

`filter(my_total__gt=0)` is `BR-77`: an order emptied for one department disappears from that
team's list while staying visible to the other.

### Reserved stock — `BR-20`, `BR-82`, `BR-83`

```python
reserved = (Position.objects
    .filter(order__status="active", order__is_deleted=False)
    .exclude(status__in=["completed", "returned"])
    .values("article")
    .annotate(reserved=Sum(F("qty_required") - F("qty_picked"))))
```

**There is no stock table.** `BR-82` means total quantity is fetched live from 1C per product
and combined with this figure at query time. Nothing drifts, so nothing needs reconciling.

---

## 11. Migrations, seed, backup

Django migrations, generated with `uv run manage.py makemigrations` and applied on deploy.
**Forward only** — correct a mistake with a new migration rather than editing an applied one.

**Seed** (`uv run manage.py seed`): one manager with a forced password change, three oils and
five parts pickers matching the real team shape, and in development a `FakeOneCClient` catalog
and order set.

**Backup** nightly at 02:00: `VACUUM INTO` a timestamped copy, which is safe on a live database
where copying the file is not, then gzip, 30-day rotation, and off-box upload. Also export
`Article` and `Barcode` to a spreadsheet — brand column included, in the shape the import
reads — so the two hand-built data sets (`BR-46`) can be
rebuilt even without the database. **The restore drill is part of M8.**

---

## 12. Rule-to-constraint map

Rules the database enforces directly, which is where they belong:

| Rule | Enforcement |
|---|---|
| BR-02 one pending position per picker | `uniq_one_pending_position_per_picker` |
| BR-14 a picker has one team | `ck_user_team_matches_role` |
| BR-31 audit is append-only | `AuditLog.save()` and `delete()` overrides |
| BR-40 never over-picked | `ck_position_not_overpicked` |
| BR-45 one product per order | `uniq_position_order_article` |
| BR-54 one device per person | `User.current_session_key` plus sign-in flush |
| BR-56 write-off carries a comment | `ck_flawed_writeoff_has_comment` |
| BR-16 forwarding carries a comment | `ck_discrepancy_forwarded_has_comment` |
| BR-60 join by brand and article | `Article.key` is the primary key and carries both; there is no name key |
| BR-90 a product is brand + article | `uniq_article_brand_article`, plus `ck_article_key_separator` |
| BR-64 idempotency | `InboxEvent` pk, `OutboxEvent.idempotency_key`, `Scan.client_uuid` |
| BR-68 yearly-resetting order number | `uniq_order_year_number` |
| BR-80 one barcode, one product | `Barcode.barcode` is the primary key |
| BR-07 distributor orders name a driver | `ck_order_distributor_has_driver` |

Everything else lives in `services.py` and is covered by a test named for its rule
([document 02, section 10](02-technical-specification.md#10-testing)).
