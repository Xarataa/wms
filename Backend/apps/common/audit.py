"""The single way to write the audit trail. BR-31, doc 02 §5.6.

Call it inside the transaction that performs the change, from `services.py` and
never from a view: the state change and its audit row belong together.

Never reach this table through a queryset. `queryset.update()` and
`queryset.delete()` bypass the model methods that make it append-only.
"""

from apps.common.models import AuditLog


def record(
    entity_type: str,
    entity_id,
    action: str,
    *,
    actor=None,
    detail: dict | None = None,
) -> AuditLog:
    return AuditLog.objects.create(
        entity_type=entity_type,
        entity_id=str(entity_id),
        action=action,
        actor=actor,
        detail=detail,
    )
