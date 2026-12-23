"""Reusable DRF permission classes.

Authorization is deny-by-default project-wide (see REST_FRAMEWORK settings);
these classes express common, composable checks. Tenant- and role-aware
permissions are introduced with their owning apps in later phases.
"""

from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsAuthenticatedAndActive(BasePermission):
    """Allow only authenticated users whose account is active."""

    message = "This account is inactive or not authenticated."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        return bool(user and user.is_authenticated and user.is_active)


class ReadOnly(BasePermission):
    """Allow only safe (read-only) methods."""

    def has_permission(self, request, view) -> bool:
        return request.method in SAFE_METHODS
