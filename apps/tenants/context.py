"""Per-request / per-task tenant context.

The active tenant is stored in a :mod:`contextvars` variable so it is isolated
per request (and per async task) rather than shared across threads. Everything
downstream — managers, services, RLS helpers — reads the *current* tenant from
here, so the tenant is resolved **once**, from the authenticated identity, and
then applied consistently.

Rule: a tenant is never accepted from an arbitrary request parameter. It is
derived from the caller's memberships (see ``services.resolve_tenant_for_user``).
"""

from contextvars import ContextVar, Token
from typing import Optional

_current_tenant: ContextVar = ContextVar("ims_current_tenant", default=None)


def get_current_tenant():
    """Return the :class:`~apps.tenants.models.Tenant` bound to this context."""
    return _current_tenant.get()


def set_current_tenant(tenant) -> Token:
    """Bind ``tenant`` as the active tenant; returns a reset token."""
    return _current_tenant.set(tenant)


def clear_current_tenant(token: Optional[Token] = None) -> None:
    """Clear the active tenant (or restore a previous value via ``token``)."""
    if token is not None:
        _current_tenant.reset(token)
    else:
        _current_tenant.set(None)


def tenant_is_active() -> bool:
    """True when a tenant is currently bound."""
    return _current_tenant.get() is not None


class TenantNotResolved(RuntimeError):
    """Raised when a tenant-scoped operation runs without a resolved tenant."""


class TenantAccessDenied(PermissionError):
    """Raised when the request asks for a tenant the identity is not a member of."""
