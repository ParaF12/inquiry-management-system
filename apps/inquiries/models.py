"""Inquiry (ticket) models for the ``inquiries`` bounded context.

Every record is tenant-scoped via :class:`~apps.tenants.models.TenantScopedModel`,
which supplies the ``tenant`` discriminator, the tenant-aware default manager and
soft-delete behaviour. Business rules (ticket-number allocation, the status state
machine) live in ``services`` — this module only declares data + invariants.
"""

from django.db import models
from django.db.models import Q, UniqueConstraint

from apps.tenants.models import TenantScopedModel


class InquiryStatus(models.TextChoices):
    """Lifecycle states of an inquiry."""

    NEW = "new", "New"
    OPEN = "open", "Open"
    PENDING = "pending", "Pending"
    ON_HOLD = "on_hold", "On Hold"
    ESCALATED = "escalated", "Escalated"
    RESOLVED = "resolved", "Resolved"
    CLOSED = "closed", "Closed"


#: The inquiry lifecycle state machine. A status may only move to one of the
#: states listed for its current value (enforced in ``services`` and validated
#: by the update serializer so clients receive a 400 rather than a 500).
ALLOWED_TRANSITIONS = {
    InquiryStatus.NEW: {
        InquiryStatus.OPEN,
        InquiryStatus.PENDING,
        InquiryStatus.ON_HOLD,
        InquiryStatus.ESCALATED,
        InquiryStatus.RESOLVED,
        InquiryStatus.CLOSED,
    },
    InquiryStatus.OPEN: {
        InquiryStatus.PENDING,
        InquiryStatus.ON_HOLD,
        InquiryStatus.ESCALATED,
        InquiryStatus.RESOLVED,
        InquiryStatus.CLOSED,
    },
    InquiryStatus.PENDING: {
        InquiryStatus.OPEN,
        InquiryStatus.ON_HOLD,
        InquiryStatus.ESCALATED,
        InquiryStatus.RESOLVED,
        InquiryStatus.CLOSED,
    },
    InquiryStatus.ON_HOLD: {
        InquiryStatus.OPEN,
        InquiryStatus.PENDING,
        InquiryStatus.ESCALATED,
        InquiryStatus.RESOLVED,
        InquiryStatus.CLOSED,
    },
    InquiryStatus.ESCALATED: {
        InquiryStatus.OPEN,
        InquiryStatus.PENDING,
        InquiryStatus.ON_HOLD,
        InquiryStatus.RESOLVED,
        InquiryStatus.CLOSED,
    },
    InquiryStatus.RESOLVED: {
        InquiryStatus.OPEN,  # reopen
        InquiryStatus.CLOSED,
    },
    InquiryStatus.CLOSED: {
        InquiryStatus.OPEN,  # reopen
    },
}

#: States that mean "work is in progress again" — entering them clears the
#: resolution/closure timestamps stamped by RESOLVED/CLOSED.
REOPENED_STATUSES = (
    InquiryStatus.OPEN,
    InquiryStatus.PENDING,
    InquiryStatus.ON_HOLD,
    InquiryStatus.ESCALATED,
)


class InquiryCategory(TenantScopedModel):
    """A tenant-scoped classification for inquiries (e.g. Billing, Bug)."""

    name = models.CharField(max_length=255)
    code = models.SlugField(max_length=64)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "Inquiry category"
        verbose_name_plural = "Inquiry categories"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_category_code_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class InquiryPriority(TenantScopedModel):
    """A tenant-configurable priority level.

    ``level`` orders priorities (higher = more urgent); ``is_default`` marks the
    level applied when a caller does not choose one.
    """

    name = models.CharField(max_length=64)
    code = models.SlugField(max_length=64)
    level = models.PositiveSmallIntegerField(
        default=0, help_text="Sort weight; higher is more urgent."
    )
    color = models.CharField(max_length=16, blank=True)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("-level", "name")
        verbose_name = "Inquiry priority"
        verbose_name_plural = "Inquiry priorities"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_priority_code_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Inquiry(TenantScopedModel):
    """A customer inquiry / support ticket (tenant-scoped)."""

    ticket_number = models.CharField(max_length=32, db_index=True)
    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inquiries",
    )
    subject = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    language = models.CharField(
        max_length=16,
        blank=True,
        default="",
        db_index=True,
        help_text="ISO language code of the inquiry, used for language-aware routing.",
    )
    category = models.ForeignKey(
        InquiryCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inquiries",
    )
    priority = models.ForeignKey(
        InquiryPriority,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inquiries",
    )
    status = models.CharField(
        max_length=16,
        choices=InquiryStatus.choices,
        default=InquiryStatus.NEW,
        db_index=True,
    )
    department = models.ForeignKey(
        "tenants.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inquiries",
    )
    assigned_agent = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_inquiries",
    )
    created_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="created_inquiries",
        help_text="The user who raised the inquiry (owning customer).",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Inquiry"
        verbose_name_plural = "Inquiries"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "ticket_number"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_ticket_number_per_tenant",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "status"], name="inq_tenant_status_idx"
            ),
            models.Index(
                fields=["tenant", "created_at"], name="inq_tenant_created_idx"
            ),
            # Reporting dimensions (Phase 11): agent workload, department
            # performance, priority mix and resolution-time scans.
            models.Index(
                fields=["tenant", "assigned_agent"],
                name="inq_tenant_agent_idx",
            ),
            models.Index(
                fields=["tenant", "department"], name="inq_tenant_dept_idx"
            ),
            models.Index(
                fields=["tenant", "priority"], name="inq_tenant_priority_idx"
            ),
            models.Index(
                fields=["tenant", "resolved_at"],
                name="inq_tenant_resolved_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.ticket_number}: {self.subject}"

    @property
    def is_closed(self) -> bool:
        return self.status == InquiryStatus.CLOSED


class InquiryStatusHistory(TenantScopedModel):
    """An immutable record of a status change on an inquiry."""

    inquiry = models.ForeignKey(
        Inquiry, on_delete=models.CASCADE, related_name="status_history"
    )
    from_status = models.CharField(max_length=16, blank=True, default="")
    to_status = models.CharField(max_length=16, choices=InquiryStatus.choices)
    changed_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inquiry_status_changes",
    )
    note = models.TextField(blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Inquiry status history"
        verbose_name_plural = "Inquiry status history"
        indexes = [
            models.Index(
                fields=["tenant", "inquiry"], name="inqhist_tenant_inq_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.inquiry_id}: {self.from_status or '—'} → {self.to_status}"
