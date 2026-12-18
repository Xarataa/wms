"""Where each barcode came from, so the spreadsheet can outrank a stopgap.

The backfill is deliberately conservative. Every row that already existed is
called `file` unless it is a `WMS-` code that no import loaded — because
`source` decides what a future import is allowed to overwrite, and guessing
"provisional" for real catalogue data would let one spreadsheet silently
replace barcodes nobody meant to touch. The distinction starts being recorded
from here; nothing already in the table is downgraded on a guess.
"""

from django.db import migrations, models

from apps.catalog.models import BarcodeSource


def classify_existing(apps, schema_editor):
    Barcode = apps.get_model("catalog", "Barcode")
    # A warehouse code that came through an import belongs to the file like any
    # other row; only one issued here and never filed is a live sticker the
    # spreadsheet may supersede.
    Barcode.objects.filter(is_internal=True, import_ref__isnull=True).update(
        source=BarcodeSource.WAREHOUSE
    )


def back_to_one_kind(apps, schema_editor):
    """Reversible: the column goes away, so its values need no unwinding."""


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="barcode",
            name="source",
            field=models.CharField(
                choices=[
                    ("file", "ფაილიდან"),
                    ("by_hand", "ხელით დამატებული"),
                    ("warehouse", "საწყობის კოდი"),
                ],
                default="file",
                max_length=16,
            ),
        ),
        migrations.RunPython(classify_existing, back_to_one_kind),
    ]
