"""`manage.py export_error_codes` — hand the frontend the error catalog.

Doc 05 §1: *every domain error code maps to a designed state — a generic
"something went wrong" is a bug (doc 02 §5.4).* That is a promise nobody can
keep by hand. Thirty-eight codes exist today; the thirty-ninth will be added to
`ERROR_CATALOG` by somebody working on the backend, who has no reason to think
about what a picker sees when it fires.

So the catalog is exported as data and committed into the frontend, where a test
asserts every code has a designed presentation. Adding an error code without
designing its screen state then fails a build rather than reaching an aisle as
an untranslated code on a grey background.

The messages themselves are **not** the frontend's problem — the server sends
both languages already, interpolated, because only the server knows the holder's
name or the excess quantity. What is exported is the shape: which codes exist,
what each one means, and which HTTP status carries it.
"""

import json
from pathlib import Path

from django.core.management.base import BaseCommand

from apps.common.errors import ERROR_CATALOG


class Command(BaseCommand):
    help = "Write the domain error catalog as JSON for the frontend (doc 05 §1)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--file",
            required=True,
            help="Where to write the JSON. Committed into Frontend/shared/src/types/.",
        )

    def handle(self, *args, **options):
        codes = {
            code: {
                "status": status,
                # Kept for reference only. Nothing renders these: the server puts
                # the interpolated text on the wire per request.
                "message": english,
                "messageKa": georgian,
            }
            for code, (status, english, georgian) in sorted(ERROR_CATALOG.items())
        }

        target = Path(options["file"])
        target.parent.mkdir(parents=True, exist_ok=True)
        # Trailing newline and sorted keys so the file is stable across runs and
        # a diff means the catalog genuinely changed.
        target.write_text(
            json.dumps(codes, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        self.stdout.write(self.style.SUCCESS(f"{len(codes)} error codes -> {target}"))
