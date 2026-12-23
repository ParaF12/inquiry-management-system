"""Database-level tenant isolation helpers (PostgreSQL Row-Level Security).

Application-level scoping (:class:`~apps.tenants.managers.TenantManager`) is the
first line of defence; RLS is the fail-closed backstop enforced by the database
itself (see ``docs/tenant-isolation.md``).

The active tenant is published to PostgreSQL via the ``app.current_tenant``
session setting. This is a no-op on non-PostgreSQL backends (e.g. the SQLite
fallback used for local development / CI), where RLS is unavailable.
"""

from django.conf import settings
from django.db import connection

TENANT_GUC = "app.current_tenant"


def rls_enabled() -> bool:
    """True only when the DB supports RLS *and* it is switched on for this env."""
    return (
        connection.vendor == "postgresql"
        and getattr(settings, "TENANT_RLS_ENABLED", False)
    )


def set_db_tenant(tenant_id) -> None:
    """Publish ``tenant_id`` to the current DB session (``None`` clears it)."""
    if not rls_enabled():
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config(%s, %s, false)",
            [TENANT_GUC, "" if tenant_id is None else str(tenant_id)],
        )


def reset_db_tenant() -> None:
    """Clear the session tenant setting."""
    set_db_tenant(None)
