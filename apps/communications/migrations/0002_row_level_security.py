"""Enable PostgreSQL Row-Level Security on the communications tables.

Extends the Phase 4 fail-closed backstop (see
``apps/tenants/migrations/0002_row_level_security.py`` and
``docs/tenant-isolation.md``) to the tenant-scoped tables introduced by the
communications context: even if application code forgot a tenant filter, the
database would return no foreign rows.

The migration is a **no-op on non-PostgreSQL backends** (e.g. the SQLite
fallback used for local development / CI), where RLS is unavailable.

Production requirement: the application DB role must **not** own these tables
(owners bypass RLS by default). Use a dedicated owner/migration role and grant
the app role ``SELECT/INSERT/UPDATE/DELETE`` only.
"""

from django.db import migrations

# Every tenant-scoped table (has a ``tenant_id`` column) in this app.
TENANT_TABLES = (
    "communications_inquirymessage",
    "communications_inquiryattachment",
    "communications_messagereadstatus",
)

POLICY_NAME = "tenant_isolation"

# NULL tenant -> predicate is NULL -> no rows visible (fail closed).
_PREDICATE = (
    "tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid"
)


def _is_postgres(schema_editor) -> bool:
    return schema_editor.connection.vendor == "postgresql"


def enable_rls(apps, schema_editor):
    """Enable RLS and (re)create the isolation policy on each tenant table."""
    if not _is_postgres(schema_editor):
        return
    with schema_editor.connection.cursor() as cursor:
        for table in TENANT_TABLES:
            cursor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
            cursor.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table};")
            cursor.execute(
                f"CREATE POLICY {POLICY_NAME} ON {table} "
                f"USING ({_PREDICATE}) WITH CHECK ({_PREDICATE});"
            )


def disable_rls(apps, schema_editor):
    """Drop the policies and disable RLS (reverse migration only)."""
    if not _is_postgres(schema_editor):
        return
    with schema_editor.connection.cursor() as cursor:
        for table in TENANT_TABLES:
            cursor.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {table};")
            cursor.execute(
                f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;"
            )


class Migration(migrations.Migration):

    dependencies = [
        ("communications", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(enable_rls, disable_rls),
    ]
