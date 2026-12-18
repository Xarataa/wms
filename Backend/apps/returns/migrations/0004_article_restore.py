"""BR-90: take the foreign key back, pointing at the product key.

The other half of the drop migration. `AddField` makes SQLite rebuild the table
and write a REFERENCES clause against `catalog_article`'s new primary key, brand
and article together.

An `AlterField` back to an identical field would not have done it: Django
compares the two, finds no change, and skips the operation — which is how this
was first written, and why every query raised `foreign key mismatch`.
"""

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0006_article_brand_and_product_key"),
        ("returns", "0003_article_release"),
    ]

    operations = [
        migrations.AddField(
            model_name="flaweditem",
            name="article",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                to="catalog.article",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="goodreturn",
            name="article",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                to="catalog.article",
            ),
            preserve_default=False,
        ),
    ]
