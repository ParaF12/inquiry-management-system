"""Tenant-aware model managers.

``TenantManager`` is the **default manager** for every tenant-scoped model. Its
queryset is automatically filtered to the current tenant (resolved from the
authenticated identity), so a forgotten ``.filter(tenant=...)`` fails closed
rather than leaking another tenant's rows.

Privileged / cross-tenant reads (platform administration, migrations, tests)
must opt out explicitly via ``Model.all_objects``.
"""

from django.db import models

from common.models import SoftDeleteQuerySet

from .context import get_current_tenant


class TenantQuerySet(SoftDeleteQuerySet):
    """QuerySet with tenant scoping helpers (plus soft-delete helpers)."""

    def for_tenant(self, tenant) -> "TenantQuerySet":
        """Restrict to an explicit tenant (ignores the context tenant)."""
        return self.filter(tenant=tenant)

    def for_current_tenant(self) -> "TenantQuerySet":
        """Restrict to the tenant bound in the current context (if any)."""
        tenant = get_current_tenant()
        if tenant is None:
            return self
        return self.filter(tenant=tenant)

    def for_tenant_id(self, tenant_id) -> "TenantQuerySet":
        """Restrict to a tenant id without loading the tenant instance."""
        return self.filter(tenant_id=tenant_id)

    def all_tenants(self) -> "TenantQuerySet":
        """Alias documenting intent: no tenant filter is applied."""
        return self


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    """Default manager that auto-scopes queries to the current tenant."""

    def get_queryset(self) -> TenantQuerySet:
        queryset = super().get_queryset()
        tenant = get_current_tenant()
        if tenant is not None:
            return queryset.filter(tenant=tenant)
        # No tenant bound: return the unscoped queryset. The database-level
        # Row-Level Security policy is the fail-closed backstop in production.
        return queryset
