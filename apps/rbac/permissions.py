"""Reusable DRF permission classes for role- and permission-based checks.

Authorization is deny-by-default project-wide; these helpers express *who* may
call an endpoint. Superusers satisfy every check. Object-level/tenant scoping is
layered on top in later phases.
"""

from rest_framework.permissions import BasePermission

from .models import RoleCode


class RoleRequired(BasePermission):
    """Succeed when the authenticated user holds any of ``required_roles``.

    A view may override the requirement by setting ``required_roles`` on itself.
    """

    required_roles: tuple = ()
    message = "You do not have the required role to perform this action."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated or not user.is_active:
            return False
        roles = getattr(view, "required_roles", None) or self.required_roles
        if not roles:
            return True
        return user.has_role(*roles)


def HasRole(*role_codes: str):  # noqa: N802 - factory returning a class
    """Return a permission class requiring any of the given role codes.

    Usage::

        permission_classes = [HasRole(RoleCode.MANAGER, RoleCode.SYSTEM_ADMIN)]
    """
    attrs = {"required_roles": tuple(role_codes)}
    name = "HasRole_" + ("_".join(role_codes) if role_codes else "Any")
    return type(name, (RoleRequired,), attrs)


class HasPermissionCode(BasePermission):
    """Succeed when the user holds the view's ``required_permission``.

    Set ``required_permission`` on the view, e.g. ``"inquiries.add_ticket"``.
    """

    message = "You lack the permission required to perform this action."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated or not user.is_active:
            return False
        code = getattr(view, "required_permission", None)
        if not code:
            return True
        return user.has_permission_code(code)


class IsSystemAdmin(RoleRequired):
    """Only the System Administrator role (or a superuser)."""

    required_roles = (RoleCode.SYSTEM_ADMIN,)
    message = "System administrator privileges are required."


class IsManagerOrAdmin(RoleRequired):
    """Manager or System Administrator."""

    required_roles = (RoleCode.MANAGER, RoleCode.SYSTEM_ADMIN)


class IsTeamLeaderOrAbove(RoleRequired):
    """Team Leader, Manager or System Administrator."""

    required_roles = (
        RoleCode.TEAM_LEADER,
        RoleCode.MANAGER,
        RoleCode.SYSTEM_ADMIN,
    )


class IsSupportAgentOrAbove(RoleRequired):
    """Support Agent, Team Leader, Manager or System Administrator."""

    required_roles = (
        RoleCode.SUPPORT_AGENT,
        RoleCode.TEAM_LEADER,
        RoleCode.MANAGER,
        RoleCode.SYSTEM_ADMIN,
    )
