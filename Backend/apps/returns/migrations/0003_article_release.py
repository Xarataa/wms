"""BR-90: let go of the product key before it moves.

`catalog.0006` moves `Article`'s primary key from the article number to brand
and article together. **SQLite records a foreign key against the column it was
created with**, so every table referencing `catalog_article(article)` has to
release it first — Django runs `PRAGMA foreign_key_check` before a migration
commits, and a child still pointing at a column that is no longer unique fails
that check inside the migration that moved the key.

Hence `run_before`. The column comes back, pointing at the new key, in the
matching restore migration.

**Dropping the column is only safe because the table is empty**, and it always
is: `catalog.0006` refuses to run against a populated catalogue, and everything
here reaches `Article` through PROTECT or CASCADE — no products means no rows
anywhere downstream.
"""

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("returns", "0002_flaweditem_dismissed_at_flaweditem_dismissed_by_and_more"),
    ]

    run_before = [
        ("catalog", "0006_article_brand_and_product_key"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="flaweditem",
            name="article",
        ),
        migrations.RemoveField(
            model_name="goodreturn",
            name="article",
        ),
    ]
