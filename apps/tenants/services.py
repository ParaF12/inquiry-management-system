"""Use-case services for the tenants context.

Business rules — tenant lifecycle, membership management, configuration, and
**tenant resolution** — live here, never in views. Cross-module access (roles)
goes through the RBAC selectors rather than importing another app's models.
"""

from typing import Iterable, Optional

from django.db import transaction

from apps.rbac.selectors import roles_for_codes

from .config import merge_tenant_settings
from .context import TenantAccessDenied
from .models import (
    Department,
    Membership,
    MembershipStatus,
    Tenant,
    TenantStatus,
)
from .selectors import (
    get_active_membership,
    memberships_for_user,
    resolve_tenant_reference,
)


# ---------------------------------------------------------------------------
# Tenant lifecycle
# ---------------------------------------------------------------------------
@transaction.atomic
def create_tenant(
    *,
    name: str,
    slug: str,
    plan: str = "standard",
    timezone: str = "UTC",
    status: str = TenantStatus.TRIAL,
    settings: Optional[dict] = None,
) -> Tenant:
    """Create a new tenant (workspace)."""
    tenant = Tenant(
        name=name,
        slug=slug,
        plan=plan,
        timezone=timezone,
        status=status,
        settings=settings or {},
    )
    tenant.save()
    return tenant


@transaction.atomic
def update_tenant_settings(tenant: Tenant, updates: dict) -> Tenant:
    """Deep-merge ``updates`` into the tenant's stored settings document."""
    tenant.settings = merge_tenant_settings(tenant, updates or {})
    tenant.save(update_fields=["settings", "updated_at"])
    return tenant


@transaction.atomic
def set_tenant_status(tenant: Tenant, *, status: str) -> Tenant:
    tenant.status = status
    tenant.save(update_fields=["status", "updated_at"])
    return tenant


# ---------------------------------------------------------------------------
# Departments
# ---------------------------------------------------------------------------
@transaction.atomic
def create_department(
    *,
    tenant: Tenant,
    name: str,
    code: str,
    parent: Optional[Department] = None,
    is_active: bool = True,
) -> Department:
    department = Department(
        tenant=tenant, name=name, code=code, parent=parent, is_active=is_active
    )
    department.save()
    return department


# ---------------------------------------------------------------------------
# Memberships (tenant ↔ user)
# ---------------------------------------------------------------------------
@transaction.atomic
def add_membership(
    *,
    tenant: Tenant,
    user,
    role_codes: Optional[Iterable[str]] = None,
    department: Optional[Department] = None,
    status: str = MembershipStatus.ACTIVE,
    is_default: bool = False,
) -> Membership:
    """Create (or revive) a user's membership in a tenant and set its roles."""
    membership = (
        Membership.all_objects.alive()
        .filter(tenant=tenant, user=user)
        .first()
    )
    if membership is None:
        membership = Membership(tenant=tenant, user=user)
    membership.status = status
    membership.department = department
    membership.save()

    if role_codes is not None:
        membership.roles.set(roles_for_codes(role_codes))

    if is_default:
        set_membership_default(membership)
    return membership


@transaction.atomic
def set_membership_roles(membership: Membership, role_codes: Iterable[str]) -> Membership:
    """Replace the per-tenant roles held by a membership."""
    membership.roles.set(roles_for_codes(role_codes))
    return membership


@transaction.atomic
def set_membership_status(membership: Membership, *, status: str) -> Membership:
    membership.status = status
    membership.save(update_fields=["status", "updated_at"])
    return membership


@transaction.atomic
def set_membership_default(membership: Membership) -> Membership:
    """Mark ``membership`` as the user's preferred tenant (at most one)."""
    Membership.all_objects.alive().filter(user=membership.user).exclude(
        pk=membership.pk
    ).update(is_default=False)
    membership.is_default = True
    membership.save(update_fields=["is_default", "updated_at"])
    return membership


# ---------------------------------------------------------------------------
# Tenant resolution  (the heart of tenant isolation)
# ---------------------------------------------------------------------------
def resolve_tenant_for_user(
    user, requested_tenant_reference=None
) -> Optional[Tenant]:
    """Resolve the active tenant for an authenticated identity.

    The tenant is **always** derived from the caller's own memberships:
    a ``requested_tenant_reference`` (slug or id) may only *select* among the
    memberships the caller already holds — it can never grant access to a
    tenant the caller is not a member of. Platform superusers (System
    Administrators) are the sole exception and may target any existing tenant.

    Returns ``None`` when the identity has no active membership and no tenant
    was requested.

    Raises:
        TenantAccessDenied: the caller requested a tenant they cannot access.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return None

    if requested_tenant_reference:
        tenant = resolve_tenant_reference(requested_tenant_reference)
        if tenant is None:
            raise TenantAccessDenied("The requested tenant does not exist.")
        if getattr(user, "is_superuser", False):
            return tenant
        if get_active_membership(user, tenant) is None:
            # Do not disclose whether the tenant exists to non-members.
            raise TenantAccessDenied(
                "You are not a member of the requested tenant."
            )
        return tenant

    memberships = memberships_for_user(user)
    membership = memberships.filter(is_default=True).first() or memberships.first()
    return membership.tenant if membership is not None else None
