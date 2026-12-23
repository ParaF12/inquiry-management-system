"""Filter parsing and application for the reporting context.

A single :class:`ReportFilters` value captures the report dimensions every
endpoint understands — date range, department, agent, priority and status —
and knows how to apply them to an ``Inquiry`` queryset (or, transitively, to
SLA instances via their inquiry).

Invalid filter values raise :class:`~django.core.exceptions.ValidationError`
so views can surface a clean ``400`` instead of a ``500``.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, time
from typing import Optional

from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.inquiries.models import Inquiry, InquiryStatus

#: Statuses that count as "work in progress" for workload-style reports.
OPEN_STATUSES = (
    InquiryStatus.NEW,
    InquiryStatus.OPEN,
    InquiryStatus.PENDING,
    InquiryStatus.ON_HOLD,
    InquiryStatus.ESCALATED,
)

FINAL_STATUSES = (InquiryStatus.RESOLVED, InquiryStatus.CLOSED)


def _parse_bound(value, *, end_of_day: bool):
    """Parse an ISO date or datetime into an aware datetime boundary."""
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value)
        # ``parse_datetime`` happily accepts a bare ``YYYY-MM-DD`` and returns
        # midnight, which would silently turn ``date_to`` into start-of-day.
        # Detect the date-only form first so the boundary flags apply.
        day = (
            parse_date(text)
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text)
            else None
        )
        if day is not None:
            parsed = datetime.combine(
                day, time.max if end_of_day else time.min
            )
        else:
            parsed = parse_datetime(text)
            if parsed is None:
                raise ValidationError(f"Invalid date value: {value!r}")
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _parse_uuid(value, field: str) -> Optional[str]:
    """Validate an id filter is a well-formed UUID (else a clean 400)."""
    if not value:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        raise ValidationError(f"Invalid {field} id: {value!r}")


@dataclass(frozen=True)
class ReportFilters:
    """Validated report dimensions parsed from query parameters."""

    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    department_id: Optional[str] = None
    agent_id: Optional[str] = None
    priority_id: Optional[str] = None
    status: Optional[str] = None

    @classmethod
    def from_params(cls, params) -> "ReportFilters":
        """Build filters from a ``request.query_params``-like mapping."""
        status = params.get("status") or None
        if status is not None and status not in InquiryStatus.values:
            raise ValidationError(f"Unknown inquiry status: {status!r}")
        return cls(
            date_from=_parse_bound(params.get("date_from"), end_of_day=False),
            date_to=_parse_bound(params.get("date_to"), end_of_day=True),
            department_id=_parse_uuid(params.get("department"), "department"),
            agent_id=_parse_uuid(params.get("agent"), "agent"),
            priority_id=_parse_uuid(params.get("priority"), "priority"),
            status=status,
        )

    def apply(self, qs):
        """Return ``qs`` narrowed to this filter set.

        The date range applies to ``created_at`` so every report answers
        "inquiries *raised* in this window" consistently.
        """
        if self.date_from is not None:
            qs = qs.filter(created_at__gte=self.date_from)
        if self.date_to is not None:
            qs = qs.filter(created_at__lte=self.date_to)
        if self.department_id:
            qs = qs.filter(department_id=self.department_id)
        if self.agent_id:
            qs = qs.filter(assigned_agent_id=self.agent_id)
        if self.priority_id:
            qs = qs.filter(priority_id=self.priority_id)
        if self.status:
            qs = qs.filter(status=self.status)
        return qs


def base_inquiry_queryset(tenant, filters: ReportFilters):
    """The tenant-scoped, filtered ``Inquiry`` queryset all reports share."""
    return filters.apply(
        Inquiry.objects.alive().filter(tenant=tenant)
    )
