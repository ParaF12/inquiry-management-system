"""Read/query helpers for the tenants context (no business logic).

Selectors that operate on *tenant-scoped* resources intentionally use the
``objects`` manager so queries are auto-filtered to the current tenant. Helpers
that must look across tenants (tenant resolution, membership lookup for an
identity) use ``all_objects`` and are marked as privileged.
"""

from typing import Optional, Set
from uuid import UUID

from django.db.models import QuerySet

from .models import Department, Membership, MembershipStatus, Tenant


# ---------------------------------------------------------------------------
# Tenants (platform-level; not tenant-scoped themselves)
# ---------------------------------------------------------------------------
def list_tenants() -> QuerySet:
    """Every live tenant, newest first is not needed — ordered by name."""
    return Tenant.objects.alive().order_by("name")


def get_tenant_by_id(tenant_id) -> Optional[Tenant]:
    """Return a live tenant by primary key, or ``None``.

    The id comes from an untrusted request, so a malformed value must return
    ``None`` rather than raising (which would surface as a 500).
    """
    if not tenant_id:
        return None
    try:
        parsed = tenant_id if isinstance(tenant_id, UUID) else UUID(str(tenant_id))
    except (ValueError, TypeError, AttributeError):
        return None
    return Tenant.objects.alive().filter(pk=parsed).first()


def get_tenant_by_slug(slug: str) -> Optional[Tenant]:
    """Return a live tenant by slug, or ``None``."""
    if not slug:
        return None
    return Tenant.objects.alive().filter(slug=slug).first()


def resolve_tenant_reference(reference) -> Optional[Tenant]:
    """Resolve a tenant from a slug or UUID reference.

    Accepts either form so clients may use the friendly slug; the caller must
    still verify membership separately (see ``services.resolve_tenant_for_user``).
    """
    if not reference:
        return None
    return get_tenant_by_slug(reference) or get_tenant_by_id(reference)


# ---------------------------------------------------------------------------
# Departments (tenant-scoped — auto-filtered by the current tenant)
# ---------------------------------------------------------------------------
def list_departments() -> QuerySet:
    return (
        Department.objects.alive()
        .select_related("parent")
        .order_by("name")
    )


def get_department(department_id) -> Optional[Department]:
    if not department_id:
        return None
    return Department.objects.alive().filter(pk=department_id).first()


# ---------------------------------------------------------------------------
# Memberships
# ---------------------------------------------------------------------------
def list_memberships() -> QuerySet:
    """Memberships of the *current* tenant with related data prefetched."""
    return (
        Membership.objects.alive()
        .select_related("user", "department")
        .prefetch_related("roles")
        .order_by("user__email")
    )


def get_membership(membership_id) -> Optional[Membership]:
    if not membership_id:
        return None
    return Membership.objects.alive().filter(pk=membership_id).first()


def memberships_for_user(user) -> QuerySet:
    """Privileged: active memberships for ``user`` across all tenants."""
    if user is None or not getattr(user, "is_authenticated", False):
        return Membership.all_objects.none()
    return (
        Membership.all_objects.alive()
        .filter(user=user, status=MembershipStatus.ACTIVE)
        .select_related("tenant")
        .order_by("joined_at", "created_at")
    )


def get_active_membership(user, tenant) -> Optional[Membership]:
    """Privileged: the user's active membership in ``tenant`` (or ``None``)."""
    if user is None or not getattr(user, "is_authenticated", False) or tenant is None:
        return None
    return (
        Membership.all_objects.alive()
        .filter(user=user, tenant=tenant, status=MembershipStatus.ACTIVE)
        .first()
    )


def effective_tenant_role_codes(user, tenant) -> Set[str]:
    """Role codes a user holds *inside* a tenant.

    Combines platform-wide roles (``user.roles``) with the per-tenant roles
    carried by the user's membership, so a global Manager is a Manager in every
    tenant they belong to and a membership can grant extra tenant-local roles.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return set()
    codes: Set[str] = set(user.roles.values_list("code", flat=True))
    membership = get_active_membership(user, tenant)
    if membership is not None:
        codes |= membership.role_codes
    return codes
