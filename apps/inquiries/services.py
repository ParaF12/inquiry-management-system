"""Use-case services for the inquiries context.

All business rules live here — ticket-number allocation, the status state
machine, and the invariants around resolution/closure — never in views. Critical
operations are wrapped in :func:`django.db.transaction.atomic` so a status change
and its history entry are committed (or rolled back) together.
"""

from typing import Iterable, Optional

from django.db import connection, transaction
from django.utils import timezone

from apps.tenants.config import get_tenant_setting
from apps.tenants.models import Tenant

from .models import (
    ALLOWED_TRANSITIONS,
    REOPENED_STATUSES,
    Inquiry,
    InquiryCategory,
    InquiryPriority,
    InquiryStatus,
    InquiryStatusHistory,
)


class InvalidStatusTransition(ValueError):
    """Raised when an inquiry is asked to move to a disallowed status."""


def is_transition_allowed(from_status: str, to_status: str) -> bool:
    """True when ``from_status`` may legally move to ``to_status``."""
    if from_status == to_status:
        return True
    return to_status in ALLOWED_TRANSITIONS.get(from_status, set())


def _assert_transition(from_status: str, to_status: str) -> None:
    if not is_transition_allowed(from_status, to_status):
        raise InvalidStatusTransition(
            f"Cannot move inquiry from '{from_status}' to '{to_status}'."
        )


def _actor_id(actor):
    """Return a user id for ``actor`` when it is an authenticated user."""
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None
    return actor.pk


def _ticket_prefix(tenant) -> str:
    """Ticket-number prefix: a per-tenant setting, else the tenant slug."""
    configured = get_tenant_setting(tenant, "tickets.prefix", default="") or ""
    source = configured or tenant.slug or "TKT"
    cleaned = "".join(ch for ch in source.upper() if ch.isalnum() or ch in "-_")
    return (cleaned or "TKT")[:10]


def _next_ticket_number(tenant) -> str:
    """Allocate the next sequential ticket number for ``tenant``.

    Callers must hold the tenant row lock (see :func:`_lock_tenant`) so two
    concurrent creates cannot allocate the same number.
    """
    used = Inquiry.all_objects.filter(tenant=tenant).count()
    return f"{_ticket_prefix(tenant)}-{used + 1:06d}"


def _lock_tenant(tenant) -> None:
    """Serialise per-tenant allocation by locking the tenant row.

    ``SELECT ... FOR UPDATE`` is unsupported on the SQLite fallback; there the
    check is skipped (SQLite serialises writers anyway).
    """
    if connection.features.has_select_for_update:
        Tenant.objects.select_for_update().filter(pk=tenant.pk).first()


def _record_history(
    inquiry: Inquiry,
    *,
    from_status: str,
    to_status: str,
    actor=None,
    note: str = "",
) -> InquiryStatusHistory:
    return InquiryStatusHistory.all_objects.create(
        tenant_id=inquiry.tenant_id,
        inquiry=inquiry,
        from_status=from_status or "",
        to_status=to_status,
        changed_by_id=_actor_id(actor),
        note=note,
    )


def _apply_status(
    inquiry: Inquiry, *, to_status: str, actor=None, note: str = ""
) -> None:
    """Validate and apply a status change, stamping timestamps + history."""
    from_status = inquiry.status
    _assert_transition(from_status, to_status)
    inquiry.status = to_status
    if to_status == InquiryStatus.RESOLVED:
        inquiry.resolved_at = timezone.now()
    elif to_status == InquiryStatus.CLOSED:
        inquiry.closed_at = timezone.now()
    elif to_status in REOPENED_STATUSES:
        # Reopening clears any previous resolution/closure timestamps.
        inquiry.resolved_at = None
        inquiry.closed_at = None
    _record_history(
        inquiry,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        note=note,
    )


# ---------------------------------------------------------------------------
# Inquiries
# ---------------------------------------------------------------------------
@transaction.atomic
def create_inquiry(
    *,
    tenant: Tenant,
    subject: str,
    description: str = "",
    language: str = "",
    customer=None,
    category: Optional[InquiryCategory] = None,
    priority: Optional[InquiryPriority] = None,
    department=None,
    assigned_agent=None,
    actor=None,
    status: str = InquiryStatus.NEW,
) -> Inquiry:
    """Create an inquiry, allocating its ticket number atomically."""
    _lock_tenant(tenant)
    inquiry = Inquiry(
        tenant=tenant,
        ticket_number=_next_ticket_number(tenant),
        subject=subject,
        description=description,
        language=language or "",
        customer=customer,
        category=category,
        priority=priority,
        department=department,
        assigned_agent=assigned_agent,
        status=status,
        created_by_id=_actor_id(actor),
    )
    inquiry.save()
    _record_history(
        inquiry,
        from_status="",
        to_status=inquiry.status,
        actor=actor,
        note="Inquiry created.",
    )
    return inquiry


@transaction.atomic
def update_inquiry(
    inquiry: Inquiry,
    *,
    actor=None,
    status: Optional[str] = None,
    note: str = "",
    **fields,
) -> Inquiry:
    """Update editable fields; route a status change through the state machine."""
    for field, value in fields.items():
        setattr(inquiry, field, value)
    if status is not None and status != inquiry.status:
        _apply_status(
            inquiry, to_status=status, actor=actor, note=note or "Status changed."
        )
    inquiry.save()
    return inquiry


@transaction.atomic
def resolve_inquiry(
    inquiry: Inquiry, *, actor=None, note: str = ""
) -> Inquiry:
    """Move an inquiry to RESOLVED and stamp ``resolved_at``."""
    _apply_status(
        inquiry,
        to_status=InquiryStatus.RESOLVED,
        actor=actor,
        note=note or "Inquiry resolved.",
    )
    inquiry.save(update_fields=["status", "resolved_at", "updated_at"])
    return inquiry


@transaction.atomic
def close_inquiry(inquiry: Inquiry, *, actor=None, note: str = "") -> Inquiry:
    """Move an inquiry to CLOSED and stamp ``closed_at``."""
    _apply_status(
        inquiry,
        to_status=InquiryStatus.CLOSED,
        actor=actor,
        note=note or "Inquiry closed.",
    )
    inquiry.save(update_fields=["status", "closed_at", "updated_at"])
    return inquiry


# ---------------------------------------------------------------------------
# Configuration: categories & priorities
# ---------------------------------------------------------------------------
@transaction.atomic
def create_category(
    *,
    tenant: Tenant,
    name: str,
    code: str,
    description: str = "",
    is_active: bool = True,
) -> InquiryCategory:
    category = InquiryCategory(
        tenant=tenant,
        name=name,
        code=code,
        description=description,
        is_active=is_active,
    )
    category.save()
    return category


@transaction.atomic
def create_priority(
    *,
    tenant: Tenant,
    name: str,
    code: str,
    level: int = 0,
    color: str = "",
    is_default: bool = False,
    is_active: bool = True,
) -> InquiryPriority:
    priority = InquiryPriority(
        tenant=tenant,
        name=name,
        code=code,
        level=level,
        color=color,
        is_default=is_default,
        is_active=is_active,
    )
    priority.save()
    if is_default:
        set_default_priority(priority)
    return priority


@transaction.atomic
def set_default_priority(priority: InquiryPriority) -> InquiryPriority:
    """Mark ``priority`` as the tenant's default (at most one)."""
    InquiryPriority.all_objects.filter(tenant_id=priority.tenant_id).exclude(
        pk=priority.pk
    ).update(is_default=False)
    priority.is_default = True
    priority.save(update_fields=["is_default", "updated_at"])
    return priority


def default_priority_for(tenant: Tenant) -> Optional[InquiryPriority]:
    """Return the tenant's configured default priority, if any."""
    return (
        InquiryPriority.objects.alive()
        .filter(tenant=tenant, is_default=True)
        .first()
    )


@transaction.atomic
def ensure_default_priorities(
    tenant: Tenant,
    levels: Iterable[tuple] = (
        ("Low", "low", 1),
        ("Medium", "medium", 2),
        ("High", "high", 3),
        ("Urgent", "urgent", 4),
    ),
) -> list:
    """Idempotently create a standard set of priorities for ``tenant``."""
    created = []
    for name, code, level in levels:
        priority = (
            InquiryPriority.all_objects.alive()
            .filter(tenant=tenant, code=code)
            .first()
        )
        if priority is None:
            priority = InquiryPriority.objects.create(
                tenant=tenant, name=name, code=code, level=level
            )
        created.append(priority)
    return created
