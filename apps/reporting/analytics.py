"""Database-driven analytics for the reporting context.

Every function here is a *read-only aggregation* over tenant-scoped rows.
The heavy lifting is pushed into the database (``Count``/``Avg`` with
``filter=`` clauses, a ``Subquery`` for first-response time and
``ExpressionWrapper`` duration math) so a report never materialises rows in
Python. The only deliberate exception is nothing — keep it that way.

All functions take an already-tenant-scoped, already-filtered inquiry
queryset (see :func:`apps.reporting.filters.base_inquiry_queryset`) plus the
raw ``filters`` object where SLA metrics need the same narrowing applied to
``SLAInstance`` through the inquiry join.
"""

from typing import Optional

from django.db.models import (
    Avg,
    Count,
    DurationField,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Subquery,
)

from apps.communications.models import InquiryMessage, MessageType
from apps.inquiries.models import Inquiry, InquiryStatus
from apps.sla.models import SLAInstance, SLAInstanceStatus

from .filters import OPEN_STATUSES, ReportFilters

#: Statuses reported individually on the overview card row.
STATUS_KEYS = (
    InquiryStatus.NEW,
    InquiryStatus.OPEN,
    InquiryStatus.PENDING,
    InquiryStatus.ON_HOLD,
    InquiryStatus.ESCALATED,
    InquiryStatus.RESOLVED,
    InquiryStatus.CLOSED,
)


def _counts_by_status(qs) -> dict:
    """One aggregate query producing every status count."""
    aggregates = {"total": Count("pk")}
    for status in STATUS_KEYS:
        aggregates[status] = Count("pk", filter=Q(status=status))
    aggregates["open_work"] = Count(
        "pk", filter=Q(status__in=OPEN_STATUSES)
    )
    return qs.aggregate(**aggregates)


def _first_reply_subquery():
    """Timestamp of the earliest non-internal agent reply per inquiry."""
    return (
        InquiryMessage.objects.filter(
            inquiry=OuterRef("pk"),
            message_type=MessageType.AGENT_REPLY,
        )
        .order_by("created_at")
        .values("created_at")[:1]
    )


def average_response_seconds(qs) -> Optional[float]:
    """Mean seconds from inquiry creation to first agent reply.

    Inquiries that never received an agent reply are excluded (the subquery
    yields ``NULL`` and ``Avg`` ignores it).
    """
    result = (
        qs.annotate(first_reply_at=Subquery(_first_reply_subquery()))
        .filter(first_reply_at__isnull=False)
        .annotate(
            response_time=ExpressionWrapper(
                F("first_reply_at") - F("created_at"),
                output_field=DurationField(),
            )
        )
        .aggregate(avg_seconds=Avg("response_time"))
    )
    avg = result.get("avg_seconds")
    return avg.total_seconds() if avg is not None else None


def average_resolution_seconds(qs) -> Optional[float]:
    """Mean seconds from creation to resolution/closure."""
    result = qs.filter(resolved_at__isnull=False).aggregate(
        avg_seconds=Avg(
            ExpressionWrapper(
                F("resolved_at") - F("created_at"),
                output_field=DurationField(),
            )
        )
    )
    avg = result.get("avg_seconds")
    return avg.total_seconds() if avg is not None else None


def _sla_queryset(inquiry_qs):
    """SLA instances belonging to the filtered inquiries (one subquery)."""
    return SLAInstance.objects.filter(inquiry_id__in=inquiry_qs.values("pk"))


def sla_metrics(inquiry_qs) -> dict:
    """SLA compliance/breach aggregates over the filtered inquiries."""
    instances = _sla_queryset(inquiry_qs)
    totals = instances.aggregate(
        total=Count("pk"),
        active=Count("pk", filter=Q(status=SLAInstanceStatus.ACTIVE)),
        paused=Count("pk", filter=Q(status=SLAInstanceStatus.PAUSED)),
        met=Count("pk", filter=Q(status=SLAInstanceStatus.MET)),
        breached_flag=Count(
            "pk",
            filter=Q(first_response_breached=True)
            | Q(resolution_breached=True),
        ),
        first_response_met=Count(
            "pk",
            filter=Q(first_response_breached=False)
            & Q(first_responded_at__isnull=False),
        ),
        resolution_met=Count(
            "pk",
            filter=Q(resolution_breached=False)
            & Q(resolved_at__isnull=False),
        ),
        first_responded=Count("pk", filter=Q(first_responded_at__isnull=False)),
        resolved=Count("pk", filter=Q(resolved_at__isnull=False)),
    )

    evaluated = totals["met"] + totals["breached_flag"]
    compliance = (
        round(100.0 * totals["met"] / evaluated, 2) if evaluated else None
    )
    fr_rate = (
        round(
            100.0
            * totals["first_response_met"]
            / totals["first_responded"],
            2,
        )
        if totals["first_responded"]
        else None
    )
    res_rate = (
        round(
            100.0 * totals["resolution_met"] / totals["resolved"], 2
        )
        if totals["resolved"]
        else None
    )
    return {
        "total_instances": totals["total"],
        "active": totals["active"],
        "paused": totals["paused"],
        "met": totals["met"],
        "breached": totals["breached_flag"],
        "compliance_percent": compliance,
        "first_response_met_percent": fr_rate,
        "resolution_met_percent": res_rate,
    }


def overview(tenant, filters: ReportFilters) -> dict:
    """The KPI payload powering the management overview cards."""
    qs = _scoped_inquiries(tenant, filters)
    counts = _counts_by_status(qs)
    sla = sla_metrics(qs)
    return {
        "filters": filters_summary(filters),
        "total": counts["total"],
        "by_status": {
            status: counts[status] for status in STATUS_KEYS
        },
        "open_work": counts["open_work"],
        "sla_compliance_percent": sla["compliance_percent"],
        "sla_breaches": sla["breached"],
        "sla_total_instances": sla["total_instances"],
        "average_response_seconds": average_response_seconds(qs),
        "average_resolution_seconds": average_resolution_seconds(qs),
    }


def agent_workload(tenant, filters: ReportFilters):
    """Per-agent inquiry counts over the filtered set, busiest first."""
    qs = _scoped_inquiries(tenant, filters).filter(
        assigned_agent__isnull=False
    )
    return (
        qs.values(
            "assigned_agent_id",
            "assigned_agent__email",
            "assigned_agent__full_name",
        )
        .annotate(
            total=Count("pk"),
            open_work=Count("pk", filter=Q(status__in=OPEN_STATUSES)),
            resolved=Count("pk", filter=Q(status=InquiryStatus.RESOLVED)),
            closed=Count("pk", filter=Q(status=InquiryStatus.CLOSED)),
            sla_breaches=Count(
                "sla_instances",
                filter=Q(sla_instances__first_response_breached=True)
                | Q(sla_instances__resolution_breached=True),
                distinct=True,
            ),
        )
        .order_by("-total", "assigned_agent__email")
    )


def department_performance(tenant, filters: ReportFilters):
    """Per-department inquiry counts over the filtered set."""
    qs = _scoped_inquiries(tenant, filters).filter(
        department__isnull=False
    )
    return (
        qs.values(
            "department_id",
            "department__name",
            "department__code",
        )
        .annotate(
            total=Count("pk"),
            open_work=Count("pk", filter=Q(status__in=OPEN_STATUSES)),
            resolved=Count("pk", filter=Q(status=InquiryStatus.RESOLVED)),
            closed=Count("pk", filter=Q(status=InquiryStatus.CLOSED)),
            sla_breaches=Count(
                "sla_instances",
                filter=Q(sla_instances__first_response_breached=True)
                | Q(sla_instances__resolution_breached=True),
                distinct=True,
            ),
        )
        .order_by("-total", "department__name")
    )


def sla_breakdown(tenant, filters: ReportFilters) -> dict:
    """SLA report: compliance plus first-response/resolution attainment."""
    qs = _scoped_inquiries(tenant, filters)
    metrics = sla_metrics(qs)
    metrics["filters"] = filters_summary(filters)
    return metrics


def inquiry_rows(tenant, filters: ReportFilters):
    """Flat, export-friendly rows for the filtered inquiry set."""
    return (
        _scoped_inquiries(tenant, filters)
        .select_related("customer", "department", "priority", "assigned_agent")
        .order_by("-created_at")
        .values(
            "ticket_number",
            "subject",
            "status",
            "language",
            "created_at",
            "resolved_at",
            "closed_at",
            "customer__name",
            "customer__email",
            "department__name",
            "priority__name",
            "assigned_agent__email",
            "assigned_agent__full_name",
        )
    )


def _scoped_inquiries(tenant, filters: ReportFilters):
    """Tenant + filter scoping shared by every analytics entry point."""
    return filters.apply(Inquiry.objects.alive().filter(tenant=tenant))


def filters_summary(filters: ReportFilters) -> dict:
    return {
        "date_from": filters.date_from.isoformat()
        if filters.date_from
        else None,
        "date_to": filters.date_to.isoformat() if filters.date_to else None,
        "department": filters.department_id,
        "agent": filters.agent_id,
        "priority": filters.priority_id,
        "status": filters.status,
    }
