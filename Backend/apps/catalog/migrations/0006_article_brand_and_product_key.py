"""BR-90: a product is a brand and an article, and the key says so.

The article was the primary key until 25 August 2026. Two manufacturers stamp
the same part number on different parts, so keyed that way JAPKO 1234 and FEBI
1234 became one row — one name, both sets of barcodes, and a scan of either box
satisfying an order line naming either.

**This migration refuses to run against a catalogue that already holds rows.**

Moving a primary key means rewriting the foreign key *values* in four other
tables, from `1234` to `JAPKO~1234`. On SQLite every step is a table rebuild
with `PRAGMA foreign_key_check` watching, and the ordering that makes it work is
already delicate — the four release migrations before this one and four restores
after it exist because a child table cannot hold a key while it moves. Adding
value rewriting on top of that would be fragile machinery that **could never run
against real data**: nothing is deployed and no production database exists (doc
06 §1). Writing it would mean shipping an untestable path for a case that cannot
occur.

So it says so out loud instead. A developer with a seeded database drops it and
re-seeds, which is what `Backend/README.md` already tells them to do:

    rm Backend/wms.sqlite3
    uv run manage.py migrate
    uv run manage.py seed --with-catalog --orders 3

The emptiness this checks for is also what makes the release migrations safe:
they drop a column, and every model reaching `Article` does so through PROTECT
or CASCADE, so no products means no rows anywhere downstream.

If this ever needs to run against data that matters, delete the guard and write
the value rewriting. The guard is here so that decision gets taken deliberately
rather than discovered afterwards.

**`replaced_by` is released and restored here, and it is a fifth release the
other four missed.** BR-89's self-referential foreign key points at this table's
own primary key, so PostgreSQL refuses to drop `catalog_article_pkey` while it
exists:

    cannot drop constraint catalog_article_pkey on table catalog_article
    because other objects depend on it

SQLite never said so, because every schema change there is a table rebuild — the
constraint is dropped and recreated as a side effect of copying the rows. This
migration therefore passed for as long as SQLite was the only engine, and failed
on the first `migrate` against PostgreSQL, three migrations into a fresh
database. The column is dropped and re-added rather than altered because the
guard above has already established that there are no rows in it to preserve.
"""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import F, Q

from apps.catalog.models import KEY_SEPARATOR


def refuse_if_populated(apps, schema_editor):
    Article = apps.get_model("catalog", "Article")
    count = Article.objects.count()
    if count:
        raise RuntimeError(
            f"catalog.0006 cannot convert {count} existing product rows to the "
            "brand+article key (BR-90). Nothing is deployed, so this is a "
            "development database: drop it and re-seed.\n"
            "  rm Backend/wms.sqlite3\n"
            "  uv run manage.py migrate\n"
            "  uv run manage.py seed --with-catalog --orders 3\n"
            "See the docstring in this migration if that is not what you meant."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0005_barcode_article_release"),
    ]

    operations = [
        migrations.RunPython(refuse_if_populated, migrations.RunPython.noop),
        migrations.RemoveConstraint(
            model_name="article",
            name="ck_article_not_replaced_by_itself",
        ),
        # BR-89's self-FK, out of the way. It is a foreign key onto this table's
        # own primary key, and PostgreSQL will not let that key be dropped while
        # something depends on it. Restored below, once the new key exists.
        migrations.RemoveField(
            model_name="article",
            name="replaced_by",
        ),
        migrations.AddField(
            model_name="article",
            name="brand",
            field=models.CharField(default="", max_length=64),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name="article",
            name="article",
            field=models.CharField(max_length=64),
        ),
        migrations.AddField(
            model_name="article",
            name="key",
            field=models.CharField(
                default="", max_length=192, primary_key=True, serialize=False
            ),
            preserve_default=False,
        ),
        # Back, now pointing at `key`. Django rebuilds the column as
        # `replaced_by_id varchar(192)` from the new primary key's type, which
        # is the whole reason it went away rather than being altered in place.
        migrations.AddField(
            model_name="article",
            name="replaced_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="replaces",
                to="catalog.article",
            ),
        ),
        migrations.AddConstraint(
            model_name="article",
            constraint=models.CheckConstraint(
                condition=~Q(replaced_by=F("key")),
                name="ck_article_not_replaced_by_itself",
            ),
        ),
        migrations.AddConstraint(
            model_name="article",
            constraint=models.UniqueConstraint(
                fields=("brand", "article"), name="uniq_article_brand_article"
            ),
        ),
        migrations.AddConstraint(
            model_name="article",
            constraint=models.CheckConstraint(
                condition=~Q(brand__contains=KEY_SEPARATOR)
                & ~Q(article__contains=KEY_SEPARATOR),
                name="ck_article_key_separator",
            ),
        ),
        migrations.AddIndex(
            model_name="article",
            index=models.Index(fields=["article"], name="ix_article_number"),
        ),
    ]
