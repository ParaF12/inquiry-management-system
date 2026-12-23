"""Read-only queries for the routing context (no business logic).

Everything here answers a *question* the assignment engine needs:

* who are the tenant's agents and what is their profile (:func:`list_agent_profiles`),
* how much work is each agent already carrying (:func:`workload_map`),
* when was each agent last assigned (:func:`last_assignment_map`),
* is an agent reachable right now (:func:`is_within_availability`),
* which agents are eligible for a given inquiry (:func:`eligible_agent_profiles`).

Tenant scoping is delegated to the ``objects`` manager (auto-filtered to the
current tenant). Where a helper must look across the whole tenant without the
context variable (bulk aggregation for the engine) it uses ``all_objects`` with
an explicit ``tenant`` filter.
"""

from collections import defaultdict
from datetime import datetime
from typing import Dict, Optional

from django.db.models import Count, Max, QuerySet
from django.utils import timezone

from apps.inquiries.models import Inquiry, InquiryStatus
from apps.tenants.context import get_current_tenant

from .models import (
    AgentAvailability,
    AgentProfile,
    AgentSkill,
    AgentStatus,
    AssignmentHistory,
)

#: Inquiry statuses that still count towards an agent's workload.
_ACTIVE_INQUIRY_STATUSES = tuple(
    status
    for status in InquiryStatus.values
    if status not in (InquiryStatus.RESOLVED, InquiryStatus.CLOSED)
)


# ---------------------------------------------------------------------------
# Agent profiles
# ---------------------------------------------------------------------------
def list_agent_profiles() -> QuerySet:
    """Agent profiles in the current tenant (active first)."""
    tenant = get_current_tenant()
    if tenant is None:
        return AgentProfile.objects.none()
    return (
        AgentProfile.objects.alive()
        .filter(tenant=tenant)
        .select_related("user", "department")
        .order_by("-is_active", "created_at")
    )


def get_agent_profile(profile_id) -> Optional[AgentProfile]:
    if not profile_id:
        return None
    return list_agent_profiles().filter(pk=profile_id).first()


def get_agent_profile_for_user(user) -> Optional[AgentProfile]:
    """The routing profile for ``user`` within the current tenant, if any."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    tenant = get_current_tenant()
    if tenant is None:
        return None
    return (
        AgentProfile.objects.alive()
        .filter(tenant=tenant, user=user)
        .first()
    )


# ---------------------------------------------------------------------------
# Workload & round-robin support (bulk, tenant-wide)
# ---------------------------------------------------------------------------
def workload_map(tenant) -> Dict:
    """Map ``agent_user_id -> open inquiry count`` for ``tenant``."""
    rows = (
        Inquiry.all_objects.filter(
            tenant=tenant,
            deleted_at__isnull=True,
            assigned_agent__isnull=False,
            status__in=_ACTIVE_INQUIRY_STATUSES,
        )
        .values("assigned_agent_id")
        .annotate(total=Count("id"))
    )
    counts = defaultdict(int)
    for row in rows:
        counts[row["assigned_agent_id"]] = row["total"]
    return counts


def agent_workload(agent_user) -> int:
    """Number of active inquiries currently assigned to ``agent_user``."""
    tenant = get_current_tenant()
    if tenant is None or agent_user is None:
        return 0
    return (
        Inquiry.objects.alive()
        .filter(
            tenant=tenant,
            assigned_agent=agent_user,
            status__in=_ACTIVE_INQUIRY_STATUSES,
        )
        .count()
    )


def last_assignment_map(tenant) -> Dict:
    """Map ``agent_user_id -> most recent assignment time`` for round-robin."""
    rows = (
        AssignmentHistory.all_objects.filter(
            tenant=tenant,
            deleted_at__isnull=True,
            agent__isnull=False,
        )
        .values("agent_id")
        .annotate(last=Max("created_at"))
    )
    return {row["agent_id"]: row["last"] for row in rows}


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------
def is_within_availability(profile: AgentProfile, at: Optional[datetime] = None) -> bool:
    """True when ``profile`` is inside one of its windows.

    An agent with **no** active windows is unconstrained (always reachable), so
    routing does not require every agent to declare a schedule.
    """
    at = at or timezone.now()
    if timezone.is_aware(at):
        at = timezone.localtime(at)
    windows = list(
        AgentAvailability.objects.alive().filter(
            tenant_id=profile.tenant_id, agent=profile, is_active=True
        )
    )
    if not windows:
        return True
    today = at.weekday()
    now = at.time()
    for window in windows:
        if window.weekday != today:
            continue
        if window.start_time <= now <= window.end_time:
            return True
    return False


# ---------------------------------------------------------------------------
# Eligibility
# ---------------------------------------------------------------------------
def eligible_agent_profiles(
    inquiry: Inquiry, *, tenant=None, auto: bool = True
) -> QuerySet:
    """Agent profiles eligible to be auto-assigned ``inquiry``.

    Applies the *hard* filters only (active, optionally available + opted-in,
    department). Workload capacity, language and ranking are applied by the
    service — language via :meth:`AgentProfile.speaks` so it works on every
    backend (JSON containment is unavailable on the SQLite fallback).
    """
    tenant = tenant or get_current_tenant() or getattr(inquiry, "tenant", None)
    if tenant is None:
        return AgentProfile.objects.none()
    queryset = AgentProfile.objects.alive().filter(
        tenant=tenant, is_active=True
    )
    if auto:
        queryset = queryset.filter(
            status=AgentStatus.AVAILABLE, accepts_auto_assignment=True
        )
    if inquiry.department_id:
        queryset = queryset.filter(department_id=inquiry.department_id)
    return queryset.select_related("user", "department")


# ---------------------------------------------------------------------------
# Agent skills & availability (listing)
# ---------------------------------------------------------------------------
def list_agent_skills() -> QuerySet:
    tenant = get_current_tenant()
    if tenant is None:
        return AgentSkill.objects.none()
    return (
        AgentSkill.objects.alive()
        .filter(tenant=tenant)
        .select_related("agent", "agent__user")
        .order_by("agent_id", "code")
    )


def list_agent_availability() -> QuerySet:
    tenant = get_current_tenant()
    if tenant is None:
        return AgentAvailability.objects.none()
    return (
        AgentAvailability.objects.alive()
        .filter(tenant=tenant)
        .select_related("agent", "agent__user")
        .order_by("agent_id", "weekday", "start_time")
    )


# ---------------------------------------------------------------------------
# Assignment history
# ---------------------------------------------------------------------------
def list_assignment_history(inquiry) -> QuerySet:
    """Full assignment history for ``inquiry``, newest first."""
    return (
        AssignmentHistory.objects.alive()
        .filter(tenant=inquiry.tenant_id, inquiry=inquiry)
        .select_related("agent", "previous_agent", "assigned_by")
        .order_by("-created_at")
    )


def current_assignment(inquiry) -> Optional[AssignmentHistory]:
    """The single current assignment row for ``inquiry`` (or ``None``)."""
    return (
        AssignmentHistory.objects.alive()
        .filter(tenant=inquiry.tenant_id, inquiry=inquiry, is_current=True)
        .select_related("agent")
        .first()
    )
