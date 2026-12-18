"""Django admin, read-only everywhere. Doc 02 §11, module 10.

**Why read-only.** Every business rule in this system lives in `services.py`
(working agreement, README). The admin writes straight to the ORM, so an
editable admin is a second, unaudited way into the database that skips BR-02's
one-position lock, BR-58's box expansion, the append-only audit log, and the
outbox event 1C is waiting for. A manager "just fixing" a quantity here would
leave the warehouse and 1C disagreeing with nothing recording why.

So the admin is an inspection window: useful at 3am when somebody needs to see
what the database actually holds, incapable of changing it. Repairs go through
the API, which runs the rules.

`ReadOnlyAdmin` lives in `common` because every app needs it and `common`
imports nothing — it stays a leaf.
"""

from django.contrib import admin
from django.contrib.auth.models import Group

from apps.common.models import AuditLog, HealthProbe

# `django.contrib.auth` registers `Group` on the admin site itself, fully
# editable, and it stays editable no matter what this module does to its own
# models — which made the admin writable in exactly the place nobody looks.
#
# Unregistered rather than made read-only, because BR-67 allows two roles and no
# third tier: permissions here come from `role` on the user, and every guard in
# `apps/common/permissions.py` reads that. A group granting `orders.change_order`
# would look like it did something and do nothing, which is worse than absent.
#
# `INSTALLED_APPS` lists `django.contrib.auth` before `apps.common`, and admin
# autodiscovery follows that order, so the registration has already happened by
# the time this line runs.
admin.site.unregister(Group)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Look, never touch.

    Three refusals rather than one: Django asks a different question for each
    of add, change and delete, and answering only `has_change_permission`
    would leave the "Add" button and the bulk-delete action working.
    """

    actions = None  # kills the bulk actions dropdown, delete included

    def get_readonly_fields(self, request, obj=None):
        """Belt and braces.

        Refusing change permission already makes Django render the form
        read-only. This makes every field read-only as well, so a subclass that
        one day grants change permission for some good reason does not silently
        open every field at the same time.
        """
        return [field.name for field in self.model._meta.fields]

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    """The audit log is append-only by design (README), so read-only here is
    not a restriction — it is the model's actual contract."""

    list_display = ("at", "entity_type", "entity_id", "action", "actor")
    list_filter = ("entity_type", "action")
    search_fields = ("entity_id", "action")
    date_hierarchy = "at"
    list_select_related = ("actor",)


@admin.register(HealthProbe)
class HealthProbeAdmin(ReadOnlyAdmin):
    list_display = ("singleton", "at")
