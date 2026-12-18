"""`manage.py purge_photos` — daily at 03:00. Doc 02 §7, BR-79.

Deletes photos older than 14 days, clears the path, and stamps
`photo_deleted_at`. **The record outlives the photo**: the register still shows
what was written off and why.

Idempotent: an already-purged row is skipped by the `photo_deleted_at` filter.
"""

from django.core.management.base import BaseCommand

from apps.returns.services import purge_photos


class Command(BaseCommand):
    help = "Delete flawed-item photos past the retention window (BR-79)."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=None)

    def handle(self, *args, **options):
        purged = purge_photos(options["days"])
        self.stdout.write(self.style.SUCCESS(f"purged={purged}"))
