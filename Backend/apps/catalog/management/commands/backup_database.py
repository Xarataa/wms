"""`manage.py backup_database` — daily at 02:00. Doc 02 §7, doc 03 §11.

A timestamped snapshot, gzipped, on a 30-day rotation, and a spreadsheet export
of articles and barcodes so the two hand-built data sets (BR-46) can be rebuilt
even without the database.

**How the snapshot is taken depends on the engine, and only that part does.**
Everything after it — the verify, the gzip, the catalog export, the rotation —
is shared, because none of it cares what produced the file.

*SQLite:* `VACUUM INTO` rather than copying the file. On a live WAL database a
plain copy can capture a torn page or miss committed data still in the WAL;
`VACUUM INTO` produces a consistent snapshot while writers continue.

*PostgreSQL:* `pg_dump`, which takes its own consistent snapshot for the same
reason, in a transaction that does not block writers. It is a separate binary,
so the image installs `postgresql-client` — and `_snapshot_postgres` says so
when it is missing, rather than letting a bare `FileNotFoundError` naming
`pg_dump` stand as the whole explanation at 02:00.

Doc 02 §11: *an untested backup is not a backup.* The restore drill is part of
M8, and `--verify` here is the cheap half of it — it reads the copy back before
the command reports success.
"""

import gzip
import os
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.common.timeutils import now

RETENTION_DAYS = 30

#: Both snapshot formats, so rotation sweeps a directory that has seen the
#: engine change under it. A machine migrated from SQLite to PostgreSQL keeps
#: whatever `.sqlite3.gz` archives it already had, and those should still age
#: out on schedule rather than sit beside the new ones forever.
SNAPSHOT_GLOBS = ("wms-*.sqlite3.gz", "wms-*.sql.gz")


class Command(BaseCommand):
    help = "Snapshot the database and export the catalog (BR-46)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--to", default=None, help="Backup directory. Defaults to <BASE_DIR>/backups."
        )
        parser.add_argument("--keep-days", type=int, default=RETENTION_DAYS)
        parser.add_argument(
            "--verify",
            action="store_true",
            help="Read the snapshot back before reporting success.",
        )

    def handle(self, *args, **options):
        target = Path(options["to"] or (settings.BASE_DIR / "backups"))
        target.mkdir(parents=True, exist_ok=True)
        stamp = now().strftime("%Y%m%d-%H%M%S")

        if connection.vendor == "postgresql":
            snapshot = self._snapshot_postgres(target, stamp)
        else:
            snapshot = self._snapshot_sqlite(target, stamp)

        if options["verify"]:
            self._verify(snapshot)

        archive = Path(f"{snapshot}.gz")
        with open(snapshot, "rb") as raw, gzip.open(archive, "wb") as compressed:
            shutil.copyfileobj(raw, compressed)
        snapshot.unlink()

        catalog = target / f"catalog-{stamp}.xlsx"
        self._export_catalog(catalog)

        removed = self._rotate(target, options["keep_days"])

        self.stdout.write(
            self.style.SUCCESS(
                f"backup={archive.name} ({archive.stat().st_size // 1024} KB) "
                f"catalog={catalog.name} rotated={removed}"
            )
        )

    # ----------------------------------------------------------------------
    # Taking the snapshot
    # ----------------------------------------------------------------------

    def _snapshot_sqlite(self, target: Path, stamp: str) -> Path:
        # SQLite refuses VACUUM inside a transaction, and the error it raises
        # says nothing about why. cron runs this in autocommit, so this only
        # fires if someone wraps the command.
        if not transaction.get_autocommit():
            raise CommandError("backup_database must run outside a transaction.")

        snapshot = target / f"wms-{stamp}.sqlite3"
        with connection.cursor() as cursor:
            cursor.execute("VACUUM INTO %s", [str(snapshot)])
        return snapshot

    def _snapshot_postgres(self, target: Path, stamp: str) -> Path:
        """`pg_dump` into a plain-SQL file.

        `--no-owner` and `--no-privileges` because the thing being restored into
        is a fresh database on some other machine, where this one's role names
        do not exist. A dump carrying its grants restores with a page of
        permission errors that read like corruption and are not.

        The password goes in the environment, never in the argument list:
        arguments are visible in `ps` to every user on the machine.
        """
        config = settings.DATABASES["default"]
        snapshot = target / f"wms-{stamp}.sql"

        env = os.environ.copy()
        if config.get("PASSWORD"):
            env["PGPASSWORD"] = config["PASSWORD"]

        command = [
            "pg_dump",
            "--no-owner",
            "--no-privileges",
            "--format=plain",
            f"--file={snapshot}",
            f"--host={config.get('HOST') or 'localhost'}",
            f"--port={config.get('PORT') or 5432}",
            f"--username={config.get('USER') or ''}",
            config["NAME"],
        ]

        try:
            result = subprocess.run(command, env=env, capture_output=True, text=True)
        except FileNotFoundError as exc:
            # By a wide margin the likeliest failure here, and the bare OSError
            # names a missing file rather than a missing package.
            raise CommandError(
                "pg_dump was not found. The backup needs the PostgreSQL client "
                "tools installed alongside the application "
                "(Debian: `apt-get install postgresql-client`)."
            ) from exc

        if result.returncode != 0:
            # A failed `pg_dump` can still leave a truncated file behind.
            # Keeping it would put something in the backup directory that
            # rotation counts as a backup and that restores into a
            # half-populated database.
            snapshot.unlink(missing_ok=True)
            raise CommandError(f"pg_dump failed ({result.returncode}): {result.stderr.strip()}")

        return snapshot

    # ----------------------------------------------------------------------
    # Reading it back
    # ----------------------------------------------------------------------

    def _verify(self, snapshot: Path) -> None:
        """A snapshot nobody can open is not a backup."""
        if snapshot.suffix == ".sql":
            self._verify_postgres(snapshot)
        else:
            self._verify_sqlite(snapshot)

    def _verify_sqlite(self, snapshot: Path) -> None:
        """`sqlite3.connect` as a context manager commits but does not close,
        and Windows refuses to unlink a file that is still open — so the
        connection is closed explicitly."""
        import sqlite3

        probe = sqlite3.connect(snapshot)
        try:
            probe.execute("SELECT count(*) FROM catalog_article").fetchone()
        finally:
            probe.close()

    def _verify_postgres(self, snapshot: Path) -> None:
        """Read the dump back and look for the catalog table in it.

        Weaker than the SQLite check, which really opens the file — restoring a
        dump needs an empty database to restore into, and creating one is the M8
        drill rather than something an unattended nightly cron should do. What
        this still catches is the failure that actually happens: a dump taken
        against the wrong database, or one that stopped after its header.
        """
        text = snapshot.read_text(encoding="utf-8", errors="replace")
        if "catalog_article" not in text:
            raise CommandError(
                f"{snapshot.name} contains no catalog_article table — the dump "
                "is empty or was taken against the wrong database."
            )

    # ----------------------------------------------------------------------

    def _export_catalog(self, path: Path) -> None:
        from apps.catalog.services import export_catalog

        export_catalog().save(path)

    def _rotate(self, target: Path, keep_days: int) -> int:
        cutoff = now() - timedelta(days=keep_days)
        stale: list[Path] = []
        for pattern in (*SNAPSHOT_GLOBS, "catalog-*.xlsx"):
            stale += list(target.glob(pattern))

        removed = 0
        for old in stale:
            if old.stat().st_mtime < cutoff.timestamp():
                old.unlink()
                removed += 1
        return removed
