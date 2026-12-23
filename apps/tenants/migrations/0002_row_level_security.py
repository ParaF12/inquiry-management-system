"""Enable PostgreSQL Row-Level Security on tenant-scoped tables.

This is the database-level, fail-closed backstop described in
``docs/tenant-isolation.md``: even if application code forgets a tenant filter,
the database returns no foreign rows.

The migration is a **no-op on non-PostgreSQL backends** (e.g. the SQLite
fallback used for local development / CI), where RLS is unavailable.

Production requirement: the application DB role must **not** be the owner of
these tables (owners bypass RLS by default). Use a dedicated owner/migration
role and grant the app role ``SELECT/INSERT/UPDATE/DELETE`` only.
"""

from django.db import migrations

# Every tenant-scoped table (has a ``tenant_id`` column).
TENANT_TABLES = (
    "tenants_department",
    "tenants_membership",
    "customers_company",
    "customers_customer",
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
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):

    dependencies = [
        ("tenants", "0001_initial"),
        ("customers", "0002_initial"),
    ]

    operations = [
        migrations.RunPython(enable_rls, disable_rls),
    ]
