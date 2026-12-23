"""Reporting API views (tenant-scoped).

Endpoints (mounted under ``/api/v1/reports/``):

* ``overview/`` — the KPI cards: status counts, SLA compliance/breaches and
  average response/resolution times.
* ``inquiries/`` — the filtered inquiry list (paginated) with CSV/Excel
  export via ``?export=csv|xlsx``.
* ``agent-workload/`` — per-agent workload table (Team Leader and above).
* ``department-performance/`` — per-department performance table (Team Leader
  and above).
* ``sla/`` — SLA compliance and first-response/resolution attainment rates.

Authorization is deny-by-default and layered on the tenant RBAC classes:
every report requires Support Agent or above *within the resolved tenant*;
workload and department reports are restricted to Team Leader and above. A
plain Support Agent is additionally scoped to their own assignments — the
``agent`` filter may only ever narrow to themselves.
"""

from dataclasses import replace

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.rbac.models import RoleCode
from apps.tenants.mixins import TenantScopedViewMixin
from apps.tenants.permissions import (
    IsTenantMember,
    IsTenantSupportAgentOrAbove,
    TenantRoleRequired,
)
from apps.tenants.selectors import effective_tenant_role_codes

from common.pagination import StandardResultsSetPagination

from . import analytics
from .exporters import MAX_EXPORT_ROWS, rows_to_csv, rows_to_xlsx
from .filters import ReportFilters

#: Tenant roles allowed to see organisation-wide workload/department reports.
ELEVATED_ROLES = (
    RoleCode.TEAM_LEADER,
    RoleCode.MANAGER,
    RoleCode.SYSTEM_ADMIN,
)

CSV_CONTENT_TYPE = "text/csv"
XLSX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
)

INQUIRY_EXPORT_HEADER = (
    "Ticket",
    "Subject",
    "Status",
    "Customer",
    "Customer Email",
    "Department",
    "Priority",
    "Agent",
    "Language",
    "Created At",
    "Resolved At",
    "Closed At",
)


def _inquiry_export_row(row) -> tuple:
    return (
        row["ticket_number"],
        row["subject"],
        row["status"],
        row["customer__name"] or "",
        row["customer__email"] or "",
        row["department__name"] or "",
        row["priority__name"] or "",
        row["assigned_agent__full_name"]
        or row["assigned_agent__email"]
        or "",
        row["language"],
        row["created_at"],
        row["resolved_at"],
        row["closed_at"],
    )


WORKLOAD_EXPORT_HEADER = (
    "Agent",
    "Email",
    "Total",
    "Open Work",
    "Resolved",
    "Closed",
    "SLA Breaches",
)


def _workload_export_row(row) -> tuple:
    return (
        row["assigned_agent__full_name"] or "",
        row["assigned_agent__email"],
        row["total"],
        row["open_work"],
        row["resolved"],
        row["closed"],
        row["sla_breaches"],
    )


DEPARTMENT_EXPORT_HEADER = (
    "Department",
    "Code",
    "Total",
    "Open Work",
    "Resolved",
    "Closed",
    "SLA Breaches",
)


def _department_export_row(row) -> tuple:
    return (
        row["department__name"],
        row["department__code"],
        row["total"],
        row["open_work"],
        row["resolved"],
        row["closed"],
        row["sla_breaches"],
    )


SLA_EXPORT_HEADER = ("Metric", "Value")


class _ReportBaseView(TenantScopedViewMixin, APIView):
    """Shared plumbing: filters, agent scoping and export responses."""

    permission_classes = [
        IsAuthenticated,
        IsTenantMember,
        IsTenantSupportAgentOrAbove,
    ]

    pagination_class = StandardResultsSetPagination

    # -- helpers ---------------------------------------------------------
    def get_filters(self, request) -> ReportFilters:
        try:
            filters = ReportFilters.from_params(request.query_params)
        except DjangoValidationError as exc:
            raise DRFValidationError(exc.messages)
        return self._scope_agent_filter(request, filters)

    def _scope_agent_filter(self, request, filters: ReportFilters):
        """Plain agents may only ever report on their own assignments."""
        user = request.user
        tenant = request.tenant
        roles = effective_tenant_role_codes(user, tenant)
        if roles.intersection(ELEVATED_ROLES) or getattr(
            user, "is_superuser", False
        ):
            return filters
        # Force the agent dimension to the caller; an explicit foreign agent
        # id is ignored rather than rejected (deny-by-default narrowing).
        return replace(filters, agent_id=str(user.pk))

    def wants_export(self, request) -> str:
        export = (request.query_params.get("export") or "").lower()
        if export in ("csv", "xlsx"):
            return export
        if export:
            raise DRFValidationError(
                {"export": "Supported values are 'csv' and 'xlsx'."}
            )
        return ""

    def export_response(self, request, filename, header, row_iter):
        """Stream ``row_iter`` as CSV or XLSX (capped at MAX_EXPORT_ROWS)."""
        fmt = self.wants_export(request)
        rows = list(row_iter)[:MAX_EXPORT_ROWS]
        truncated = len(rows) >= MAX_EXPORT_ROWS
        if fmt == "csv":
            content = rows_to_csv(header, rows)
            if truncated:
                content += "# truncated at %d rows\n" % MAX_EXPORT_ROWS
            response = HttpResponse(content, content_type=CSV_CONTENT_TYPE)
        else:  # xlsx
            response = HttpResponse(
                rows_to_xlsx(header, rows), content_type=XLSX_CONTENT_TYPE
            )
        response["Content-Disposition"] = (
            f'attachment; filename="{filename}.{fmt or "csv"}"'
        )
        return response

    def paginated(self, request, queryset, serializer_row):
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request)
        return paginator.get_paginated_response(
            [serializer_row(row) for row in page]
        )


# ---------------------------------------------------------------------------
# KPI overview
# ---------------------------------------------------------------------------
class ReportOverviewView(_ReportBaseView):
    """``GET /reports/overview/`` — status counts + SLA + timing KPIs."""

    def get(self, request, *args, **kwargs):
        filters = self.get_filters(request)
        return Response(
            analytics.overview(request.tenant, filters)
        )


# ---------------------------------------------------------------------------
# Filtered inquiry list + export
# ---------------------------------------------------------------------------
class ReportInquiriesView(_ReportBaseView):
    """``GET /reports/inquiries/`` — paginated rows or CSV/XLSX export."""

    def get(self, request, *args, **kwargs):
        filters = self.get_filters(request)
        qs = analytics.inquiry_rows(request.tenant, filters)

        export = self.wants_export(request)
        if export:
            return self.export_response(
                request,
                "inquiries-report",
                INQUIRY_EXPORT_HEADER,
                (_inquiry_export_row(row) for row in qs.iterator()),
            )

        return self.paginated(request, qs, _inquiry_list_row)


def _inquiry_list_row(row) -> dict:
    return {
        "ticket_number": row["ticket_number"],
        "subject": row["subject"],
        "status": row["status"],
        "language": row["language"],
        "created_at": row["created_at"],
        "resolved_at": row["resolved_at"],
        "closed_at": row["closed_at"],
        "customer": {
            "name": row["customer__name"],
            "email": row["customer__email"],
        },
        "department": row["department__name"],
        "priority": row["priority__name"],
        "agent": row["assigned_agent__full_name"]
        or row["assigned_agent__email"],
    }


# ---------------------------------------------------------------------------
# Agent workload (Team Leader and above)
# ---------------------------------------------------------------------------
class _ElevatedReportPermission(TenantRoleRequired):
    required_roles = ELEVATED_ROLES


class ReportAgentWorkloadView(_ReportBaseView):
    """``GET /reports/agent-workload/`` — per-agent counts."""

    permission_classes = _ReportBaseView.permission_classes + [
        _ElevatedReportPermission
    ]

    def get(self, request, *args, **kwargs):
        filters = self.get_filters(request)
        qs = analytics.agent_workload(request.tenant, filters)

        export = self.wants_export(request)
        if export:
            return self.export_response(
                request,
                "agent-workload",
                WORKLOAD_EXPORT_HEADER,
                (_workload_export_row(row) for row in qs.iterator()),
            )

        return self.paginated(request, qs, _workload_row)


def _workload_row(row) -> dict:
    return {
        "agent_id": str(row["assigned_agent_id"]),
        "agent": row["assigned_agent__full_name"],
        "email": row["assigned_agent__email"],
        "total": row["total"],
        "open_work": row["open_work"],
        "resolved": row["resolved"],
        "closed": row["closed"],
        "sla_breaches": row["sla_breaches"],
    }


# ---------------------------------------------------------------------------
# Department performance (Team Leader and above)
# ---------------------------------------------------------------------------
class ReportDepartmentPerformanceView(_ReportBaseView):
    """``GET /reports/department-performance/`` — per-department counts."""

    permission_classes = _ReportBaseView.permission_classes + [
        _ElevatedReportPermission
    ]

    def get(self, request, *args, **kwargs):
        filters = self.get_filters(request)
        qs = analytics.department_performance(request.tenant, filters)

        export = self.wants_export(request)
        if export:
            return self.export_response(
                request,
                "department-performance",
                DEPARTMENT_EXPORT_HEADER,
                (_department_export_row(row) for row in qs.iterator()),
            )

        return self.paginated(request, qs, _department_row)


def _department_row(row) -> dict:
    return {
        "department_id": str(row["department_id"]),
        "department": row["department__name"],
        "code": row["department__code"],
        "total": row["total"],
        "open_work": row["open_work"],
        "resolved": row["resolved"],
        "closed": row["closed"],
        "sla_breaches": row["sla_breaches"],
    }


# ---------------------------------------------------------------------------
# SLA report
# ---------------------------------------------------------------------------
class ReportSLAView(_ReportBaseView):
    """``GET /reports/sla/`` — compliance and attainment rates."""

    def get(self, request, *args, **kwargs):
        filters = self.get_filters(request)
        report = analytics.sla_breakdown(request.tenant, filters)

        export = self.wants_export(request)
        if export:
            rows = [(key, value) for key, value in report.items() if key != "filters"]
            return self.export_response(
                request, "sla-report", SLA_EXPORT_HEADER, iter(rows)
            )
        return Response(report)
