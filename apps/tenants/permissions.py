"""Tenant-aware DRF permission classes.

These layer *on top of* the platform RBAC permissions in
``apps/rbac/permissions.py``: where the latter answer "what may this user do
anywhere?", these answer "…within the tenant resolved for this request?".

Deny-by-default: every class returns ``False`` unless a tenant has been
resolved for the request (by :class:`~apps.tenants.mixins.TenantScopedViewMixin`).
"""

from rest_framework.permissions import BasePermission

from apps.rbac.models import RoleCode

from .selectors import effective_tenant_role_codes


class IsTenantMember(BasePermission):
    """Require an authenticated user with a resolved, active tenant."""

    message = "No active tenant membership could be resolved for this request."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated or not user.is_active:
            return False
        return getattr(request, "tenant", None) is not None


class TenantRoleRequired(BasePermission):
    """Succeed when the caller holds any of ``required_roles`` *in the tenant*."""

    required_roles: tuple = ()
    message = "You do not have the required role within this tenant."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        tenant = getattr(request, "tenant", None)
        if (
            tenant is None
            or not user
            or not user.is_authenticated
            or not user.is_active
        ):
            return False
        if getattr(user, "is_superuser", False):
            return True
        roles = getattr(view, "required_tenant_roles", None) or self.required_roles
        if not roles:
            return True
        return bool(effective_tenant_role_codes(user, tenant).intersection(roles))


def HasTenantRole(*role_codes: str):  # noqa: N802 - factory returning a class
    """Return a permission class requiring any of the given tenant role codes.

    Usage::

        permission_classes = [
            IsTenantMember,
            HasTenantRole(RoleCode.MANAGER, RoleCode.SYSTEM_ADMIN),
        ]
    """
    attrs = {"required_roles": tuple(role_codes)}
    name = "HasTenantRole_" + ("_".join(role_codes) if role_codes else "Any")
    return type(name, (TenantRoleRequired,), attrs)


class IsTenantManagerOrAdmin(TenantRoleRequired):
    """Manager or System Administrator *within the resolved tenant*."""

    required_roles = (RoleCode.MANAGER, RoleCode.SYSTEM_ADMIN)


class IsTenantSupportAgentOrAbove(TenantRoleRequired):
    """Support Agent or above *within the resolved tenant*."""

    required_roles = (
        RoleCode.SUPPORT_AGENT,
        RoleCode.TEAM_LEADER,
        RoleCode.MANAGER,
        RoleCode.SYSTEM_ADMIN,
    )
