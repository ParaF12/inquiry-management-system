"""Read-only queries for the SLA context (no business logic).

Everything here answers a *question*: which policies/calendars exist, what the
live clock for an inquiry looks like, which instances are at risk or breached,
and how a tenant is performing overall (:func:`sla_report`).

Tenant scoping is delegated to the tenant-aware ``objects`` manager. Where a
helper aggregates tenant-wide (for reporting, unbound to a request) it uses
``all_objects`` with an explicit ``tenant`` filter.
"""

from collections import OrderedDict
from typing import Dict, Optional

from django.db.models import QuerySet
from django.utils import timezone

from apps.inquiries.selectors import can_view_all_inquiries
from apps.tenants.context import get_current_tenant

from .models import (
    SLAInstance,
    SLAInstanceStatus,
    SLAPolicy,
    BusinessHours,
    EscalationEvent,
    EscalationRule,
    HolidayCalendar,
)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
def list_business_hours() -> QuerySet:
    tenant = get_current_tenant()
    if tenant is None:
        return BusinessHours.objects.none()
    return BusinessHours.objects.alive().filter(tenant=tenant).order_by("name")


def get_business_hours(obj_id) -> Optional[BusinessHours]:
    if not obj_id:
        return None
    return list_business_hours().filter(pk=obj_id).first()


def list_holiday_calendars() -> QuerySet:
    tenant = get_current_tenant()
    if tenant is None:
        return HolidayCalendar.objects.none()
    return HolidayCalendar.objects.alive().filter(tenant=tenant).order_by("name")


def get_holiday_calendar(obj_id) -> Optional[HolidayCalendar]:
    if not obj_id:
        return None
    return list_holiday_calendars().filter(pk=obj_id).first()


def list_policies() -> QuerySet:
    tenant = get_current_tenant()
    if tenant is None:
        return SLAPolicy.objects.none()
    return (
        SLAPolicy.objects.alive()
        .filter(tenant=tenant)
        .select_related("priority", "business_hours", "holiday_calendar")
        .order_by("name")
    )


def get_policy(policy_id) -> Optional[SLAPolicy]:
    if not policy_id:
        return None
    return list_policies().filter(pk=policy_id).first()


def list_escalation_rules(policy=None) -> QuerySet:
    tenant = get_current_tenant()
    if tenant is None:
        return EscalationRule.objects.none()
    queryset = EscalationRule.objects.alive().filter(tenant=tenant)
    if policy is not None:
        queryset = queryset.filter(policy=policy)
    return queryset.select_related("policy", "escalate_to", "target_priority").order_by(
        "policy_id", "trigger", "order"
    )


# ---------------------------------------------------------------------------
# Instances
# ---------------------------------------------------------------------------
def get_active_instance(inquiry) -> Optional[SLAInstance]:
    """The live clock for ``inquiry`` (or ``None`` when no SLA applies)."""
    if inquiry is None:
        return None
    return (
        SLAInstance.objects.alive()
        .filter(tenant_id=inquiry.tenant_id, inquiry=inquiry)
        .select_related("policy")
        .first()
    )


def list_instances(*, user=None) -> QuerySet:
    """Instances visible to ``user`` (customers only see their own inquiries)."""
    tenant = get_current_tenant()
    if tenant is None:
        return SLAInstance.objects.none()
    queryset = (
        SLAInstance.objects.alive()
        .filter(tenant=tenant)
        .select_related("inquiry", "policy")
    )
    if user is not None and not can_view_all_inquiries(user):
        queryset = queryset.filter(inquiry__created_by=user)
    return queryset


def list_escalation_events(instance) -> QuerySet:
    return (
        EscalationEvent.objects.alive()
        .filter(tenant_id=instance.tenant_id, instance=instance)
        .select_related("rule", "target_user")
        .order_by("-created_at")
    )


def active_instances(tenant=None) -> QuerySet:
    """Every unlocked clock (ACTIVE/PAUSED) — the sweep's work list."""
    tenant = tenant or get_current_tenant()
    if tenant is None:
        return SLAInstance.objects.none()
    return (
        SLAInstance.all_objects.alive()
        .filter(
            tenant=tenant,
            status__in=(SLAInstanceStatus.ACTIVE, SLAInstanceStatus.PAUSED),
        )
        .select_related("inquiry")
    )


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def sla_report(tenant=None, *, since=None) -> Dict:
    """Aggregate SLA performance for ``tenant`` (defaults to the current one).

    ``since`` optionally limits the window to instances created after a date.
    Rates are expressed as whole percentages (0–100).
    """
    tenant = tenant or get_current_tenant()
    empty = {
        "total": 0,
        "active": 0,
        "paused": 0,
        "met": 0,
        "breached": 0,
        "cancelled": 0,
        "warning_sent": 0,
        "first_response_breached": 0,
        "resolution_breached": 0,
        "overdue": 0,
        "met_rate": 0,
        "breach_rate": 0,
        "first_response_breach_rate": 0,
        "avg_first_response_minutes": 0,
        "avg_resolution_minutes": 0,
    }
    if tenant is None:
        return empty

    queryset = SLAInstance.all_objects.alive().filter(tenant=tenant)
    if since is not None:
        queryset = queryset.filter(created_at__gte=since)

    now = timezone.now()
    counts = OrderedDict.fromkeys(empty, 0)
    first_response_seconds = []
    resolution_seconds = []

    for instance in queryset:
        counts["total"] += 1
        if instance.status == SLAInstanceStatus.ACTIVE:
            counts["active"] += 1
            if (
                instance.first_responded_at is None
                and instance.first_response_due_at < now
            ) or (
                instance.resolved_at is None
                and instance.resolution_due_at < now
            ):
                counts["overdue"] += 1
        elif instance.status == SLAInstanceStatus.PAUSED:
            counts["paused"] += 1
        elif instance.status == SLAInstanceStatus.MET:
            counts["met"] += 1
        elif instance.status == SLAInstanceStatus.BREACHED:
            counts["breached"] += 1
        elif instance.status == SLAInstanceStatus.CANCELLED:
            counts["cancelled"] += 1

        if instance.warning_sent_at is not None:
            counts["warning_sent"] += 1
        if instance.first_response_breached:
            counts["first_response_breached"] += 1
        if instance.resolution_breached:
            counts["resolution_breached"] += 1
        if instance.first_responded_at is not None:
            first_response_seconds.append(
                (instance.first_responded_at - instance.started_at).total_seconds()
            )
        if instance.resolved_at is not None:
            resolution_seconds.append(
                (instance.resolved_at - instance.started_at).total_seconds()
            )

    total = counts["total"]
    counts["met_rate"] = round(counts["met"] * 100 / total) if total else 0
    counts["breach_rate"] = round(counts["breached"] * 100 / total) if total else 0
    counts["first_response_breach_rate"] = (
        round(counts["first_response_breached"] * 100 / total) if total else 0
    )
    counts["avg_first_response_minutes"] = (
        round(sum(first_response_seconds) / len(first_response_seconds) / 60)
        if first_response_seconds
        else 0
    )
    counts["avg_resolution_minutes"] = (
        round(sum(resolution_seconds) / len(resolution_seconds) / 60)
        if resolution_seconds
        else 0
    )
    return counts
