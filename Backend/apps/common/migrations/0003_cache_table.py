"""Create the cache table the sign-in throttle counts in.

`manage.py createcachetable` would do this, but only if somebody remembers to
run it. A throttle whose backing store is missing fails open — every attempt is
allowed and nothing looks wrong — so the table is created by migration instead
of by a deployment step (doc 04 §9).
"""

from django.core.management import call_command
from django.db import migrations


def create_cache_table(apps, schema_editor):
    call_command("createcachetable", "wms_cache", database=schema_editor.connection.alias)


def drop_cache_table(apps, schema_editor):
    schema_editor.execute("DROP TABLE IF EXISTS wms_cache")


class Migration(migrations.Migration):
    dependencies = [("common", "0002_healthprobe")]

    operations = [migrations.RunPython(create_cache_table, drop_cache_table)]
