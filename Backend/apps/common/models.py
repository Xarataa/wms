"""Cross-cutting tables. Doc 03 §9.

Revision 1 kept `audit_log` append-only with SQLite triggers. Django's schema
editor rebuilds tables during many migrations and can drop triggers attached to
them, so enforcement lives on the model instead (doc 02 §5.6). A database-level
rule returns after the PostgreSQL move.
"""

from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """BR-31: every status change records who and when. Append-only, kept forever.

    Rows are written inside the same transaction as the change they describe, so
    a rolled-back change takes its audit row with it.
    """

    entity_type = models.CharField(max_length=48)
    entity_id = models.CharField(max_length=64)
    action = models.CharField(max_length=48)
    # BR-86 deactivates accounts rather than deleting them, so in practice the
    # actor always resolves. NULL means the change came from a job or from 1C.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_entries",
    )
    at = models.DateTimeField(auto_now_add=True)
    detail = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "audit_log"
        indexes = [
            models.Index(fields=["entity_type", "entity_id", "at"], name="ix_audit_entity"),
            models.Index(fields=["actor", "at"], name="ix_audit_actor"),
        ]

    def __str__(self) -> str:
        return f"{self.entity_type}:{self.entity_id} {self.action}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise RuntimeError("AuditLog is append-only")  # BR-31
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditLog is append-only")  # BR-31


class HealthProbe(models.Model):
    """The row `GET /health` rewrites to prove the disk still accepts writes.

    A read proves almost nothing on a WAL database. The failure worth catching
    is a full or read-only disk, and only a write finds it — so the probe
    writes. It goes through the ORM rather than raw SQL because doc 02 §3.2
    keeps raw SQL out of everything except migrations, which is what keeps the
    PostgreSQL move a settings change.

    Exactly one row, rewritten in place, so the table never grows.
    """

    singleton = models.PositiveSmallIntegerField(primary_key=True, default=1)
    at = models.DateTimeField()

    class Meta:
        db_table = "health_probe"

    def __str__(self) -> str:
        return f"health probe {self.at:%Y-%m-%d %H:%M:%S}"
