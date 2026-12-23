"""Read/query helpers for the inquiries context (no business logic).

Tenant-scoped selectors use the ``objects`` manager (auto-filtered to the
current tenant) and additionally apply an explicit tenant filter as a
belt-and-braces guard. Visibility rules live here too: staff roles see every
inquiry in the tenant, while a caller holding only the Customer role is limited
to the inquiries they raised themselves.
"""

from typing import Optional

from django.db.models import QuerySet

from apps.rbac.models import RoleCode
from apps.tenants.context import get_current_tenant
from apps.tenants.selectors import effective_tenant_role_codes

from .models import (
    Inquiry,
    InquiryCategory,
    InquiryPriority,
    InquiryStatusHistory,
)

#: Roles allowed to see every inquiry in a tenant.
_STAFF_ROLE_CODES = frozenset(
    {
        RoleCode.SUPPORT_AGENT,
        RoleCode.TEAM_LEADER,
        RoleCode.MANAGER,
        RoleCode.SYSTEM_ADMIN,
    }
)


def can_view_all_inquiries(user) -> bool:
    """True when ``user`` may see every inquiry in the resolved tenant.

    Superusers always may; everyone else must hold a staff role *within the
    tenant* (platform roles and per-tenant membership roles are unioned).
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    tenant = get_current_tenant()
    if tenant is None:
        return False
    return bool(effective_tenant_role_codes(user, tenant) & _STAFF_ROLE_CODES)


def list_inquiries(*, user=None) -> QuerySet:
    """Inquiries visible to ``user`` within the resolved tenant.

    Fails closed: with no tenant bound the queryset is empty. A non-staff
    caller only sees the inquiries they raised (``created_by``).
    """
    tenant = get_current_tenant()
    if tenant is None:
        return Inquiry.objects.none()
    queryset = (
        Inquiry.objects.alive()
        .filter(tenant=tenant)
        .select_related(
            "customer",
            "category",
            "priority",
            "department",
            "assigned_agent",
            "created_by",
        )
    )
    if user is not None and not can_view_all_inquiries(user):
        queryset = queryset.filter(created_by=user)
    return queryset


def get_inquiry(inquiry_id, *, user=None) -> Optional[Inquiry]:
    if not inquiry_id:
        return None
    return list_inquiries(user=user).filter(pk=inquiry_id).first()


def list_status_history(inquiry) -> QuerySet:
    """Status history for ``inquiry``, newest first."""
    return (
        InquiryStatusHistory.objects.alive()
        .filter(tenant=inquiry.tenant_id, inquiry=inquiry)
        .select_related("changed_by")
        .order_by("-created_at")
    )


# ---------------------------------------------------------------------------
# Configuration: categories & priorities
# ---------------------------------------------------------------------------
def list_categories() -> QuerySet:
    tenant = get_current_tenant()
    if tenant is None:
        return InquiryCategory.objects.none()
    return InquiryCategory.objects.alive().filter(tenant=tenant).order_by("name")


def get_category(category_id) -> Optional[InquiryCategory]:
    if not category_id:
        return None
    return list_categories().filter(pk=category_id).first()


def list_priorities() -> QuerySet:
    tenant = get_current_tenant()
    if tenant is None:
        return InquiryPriority.objects.none()
    return (
        InquiryPriority.objects.alive()
        .filter(tenant=tenant)
        .order_by("-level", "name")
    )


def get_priority(priority_id) -> Optional[InquiryPriority]:
    if not priority_id:
        return None
    return list_priorities().filter(pk=priority_id).first()
