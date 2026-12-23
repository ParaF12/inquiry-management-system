"""SLA (service-level agreement) models for the ``sla`` bounded context.

This module owns everything about **how fast an inquiry must be answered and
resolved**, and what happens when that promise is at risk of being broken:

* :class:`BusinessHours` — a named working calendar (weekly windows + timezone).
* :class:`HolidayCalendar` — a named set of non-working dates.
* :class:`SLAPolicy` — targets (first-response / resolution minutes), the
  calendar to measure them against, priority targeting, warning threshold and
  the statuses that *pause* the clock.
* :class:`SLAInstance` — the live clock for one inquiry: the absolute deadlines
  persisted in PostgreSQL plus the pause/breach bookkeeping.
* :class:`EscalationRule` — what to do (notify, escalate the status, reassign,
  raise the priority) when a warning or a breach fires.
* :class:`EscalationEvent` — an idempotency ledger: a partial unique constraint
  guarantees a given rule fires **at most once** per instance, so a retried or
  overlapping Celery sweep can never emit duplicate escalation events.

Only data + invariants live here; all deadline arithmetic lives in
``business_hours`` and all decisions live in ``services``.
"""

from django.db import models
from django.db.models import Q, UniqueConstraint

from apps.tenants.models import TenantScopedModel

from .business_hours import normalize_holidays, normalize_windows, resolve_timezone

# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------
class SLAInstanceStatus(models.TextChoices):
    """Lifecycle of the SLA clock attached to a single inquiry."""

    ACTIVE = "active", "Active"
    PAUSED = "paused", "Paused"
    MET = "met", "Met"
    BREACHED = "breached", "Breached"
    CANCELLED = "cancelled", "Cancelled"


#: Statuses that are *final* — once reached the clock is no longer evaluated.
FINAL_SLA_STATUSES = (
    SLAInstanceStatus.MET,
    SLAInstanceStatus.BREACHED,
    SLAInstanceStatus.CANCELLED,
)


class EscalationTrigger(models.TextChoices):
    """The SLA moment an escalation rule reacts to."""

    WARNING = "warning", "Warning threshold reached"
    FIRST_RESPONSE_BREACH = "first_response_breach", "First response breached"
    RESOLUTION_BREACH = "resolution_breach", "Resolution breached"


class EscalationAction(models.TextChoices):
    """What an escalation rule does when it fires."""

    NOTIFY = "notify", "Notify (emit event)"
    ESCALATE_STATUS = "escalate_status", "Move inquiry to Escalated"
    REASSIGN = "reassign", "Reassign to another agent"
    RAISE_PRIORITY = "raise_priority", "Raise the inquiry priority"


# ---------------------------------------------------------------------------
# Working calendars
# ---------------------------------------------------------------------------
class BusinessHours(TenantScopedModel):
    """A named weekly working calendar used to measure business hours.

    ``schedule`` is a list of ``{"weekday": 0-6, "start": "HH:MM", "end":
    "HH:MM"}`` entries (Monday = 0). An **empty** schedule means the clock runs
    24×7. ``timezone`` is the zone "09:00" is interpreted in.
    """

    name = models.CharField(max_length=128)
    timezone = models.CharField(max_length=64, default="UTC")
    schedule = models.JSONField(
        default=list,
        blank=True,
        help_text="Working windows: [{'weekday':0,'start':'09:00','end':'17:00'}, …].",
    )
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "Business hours"
        verbose_name_plural = "Business hours"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "name"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_business_hours_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.timezone})"

    @property
    def tzinfo(self):
        """The calendar's tzinfo (falls back to UTC for an unknown name)."""
        return resolve_timezone(self.timezone)

    @property
    def windows(self) -> dict:
        """Normalised ``{weekday: [(start, end), …]}`` windows."""
        return normalize_windows(self.schedule)


class HolidayCalendar(TenantScopedModel):
    """A named set of non-working dates.

    ``holidays`` is a list of ``{"date": "YYYY-MM-DD", "name": "…"}`` entries;
    a plain ``"YYYY-MM-DD"`` string is also accepted. Holidays contribute no
    working time when a deadline is computed.
    """

    name = models.CharField(max_length=128)
    holidays = models.JSONField(
        default=list,
        blank=True,
        help_text="Non-working dates: [{'date':'2026-01-01','name':'New Year'}, …].",
    )
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "Holiday calendar"
        verbose_name_plural = "Holiday calendars"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "name"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_holiday_calendar_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def date_set(self) -> set:
        """The holidays as a set of :class:`datetime.date`."""
        return normalize_holidays(self.holidays)


# ---------------------------------------------------------------------------
# SLA policy
# ---------------------------------------------------------------------------
class SLAPolicy(TenantScopedModel):
    """Targets and pause rules for a tenant (optionally per priority).

    A policy with a ``priority`` targets that priority specifically; a policy
    with no priority is the tenant-wide default. ``first_response_minutes`` and
    ``resolution_minutes`` are **business minutes** measured against
    ``business_hours``/``holiday_calendar`` (or 24×7 when none is set).
    """

    name = models.CharField(max_length=128)
    priority = models.ForeignKey(
        "inquiries.InquiryPriority",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sla_policies",
        help_text="When set, the policy applies only to this priority.",
    )
    business_hours = models.ForeignKey(
        BusinessHours,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sla_policies",
    )
    holiday_calendar = models.ForeignKey(
        HolidayCalendar,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sla_policies",
    )
    first_response_minutes = models.PositiveIntegerField(
        default=60, help_text="Business minutes allowed for the first response."
    )
    resolution_minutes = models.PositiveIntegerField(
        default=480, help_text="Business minutes allowed to resolve the inquiry."
    )
    warning_threshold_percent = models.PositiveSmallIntegerField(
        default=80,
        help_text="Emit a warning once this % of the budget has elapsed.",
    )
    pause_statuses = models.JSONField(
        default=list,
        blank=True,
        help_text="Inquiry statuses that pause the clock, e.g. ['pending','on_hold'].",
    )
    is_default = models.BooleanField(
        default=False, help_text="Tenant-wide fallback policy."
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "SLA policy"
        verbose_name_plural = "SLA policies"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "name"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_sla_policy_per_tenant",
            ),
            # At most one default per priority …
            UniqueConstraint(
                fields=["tenant", "priority"],
                condition=Q(
                    is_default=True,
                    priority__isnull=False,
                    deleted_at__isnull=True,
                ),
                name="uniq_default_sla_policy_per_priority",
            ),
            # … and at most one *tenant-wide* default.
            UniqueConstraint(
                fields=["tenant"],
                condition=Q(
                    is_default=True,
                    priority__isnull=True,
                    deleted_at__isnull=True,
                ),
                name="uniq_default_sla_policy_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        target = self.priority.name if self.priority_id else "all priorities"
        return f"{self.name} [{target}]"

    @property
    def windows(self) -> dict:
        return self.business_hours.windows if self.business_hours_id else {}

    @property
    def holidays(self) -> set:
        return (
            self.holiday_calendar.date_set if self.holiday_calendar_id else set()
        )

    @property
    def timezone_name(self) -> str:
        if self.business_hours_id:
            return self.business_hours.timezone
        return "UTC"

    def pauses_on(self, status: str) -> bool:
        """True when ``status`` should pause the clock under this policy."""
        return status in set(self.pause_statuses or [])

    def snapshot(self) -> dict:
        """A durable, self-contained copy of the policy's deadline inputs.

        Stored on the instance so later edits to (or deletion of) the policy can
        never change an inquiry's already-computed deadlines.
        """
        return {
            "policy_id": str(self.pk),
            "policy_name": self.name,
            "first_response_minutes": self.first_response_minutes,
            "resolution_minutes": self.resolution_minutes,
            "warning_threshold_percent": self.warning_threshold_percent,
            "pause_statuses": list(self.pause_statuses or []),
            "schedule": list(self.business_hours.schedule)
            if self.business_hours_id
            else [],
            "holidays": list(self.holiday_calendar.holidays)
            if self.holiday_calendar_id
            else [],
            "timezone": self.timezone_name,
        }


# ---------------------------------------------------------------------------
# SLA instance (the live clock)
# ---------------------------------------------------------------------------
class SLAInstance(TenantScopedModel):
    """The SLA clock for one inquiry.

    Deadlines are absolute, timezone-aware timestamps persisted in PostgreSQL —
    no in-memory timer is ever relied upon. ``policy_snapshot`` makes the
    instance self-contained, and a partial unique constraint allows **one live
    instance per inquiry** so a duplicated start cannot double the clock.
    """

    inquiry = models.ForeignKey(
        "inquiries.Inquiry",
        on_delete=models.CASCADE,
        related_name="sla_instances",
    )
    policy = models.ForeignKey(
        SLAPolicy,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="instances",
    )
    status = models.CharField(
        max_length=16,
        choices=SLAInstanceStatus.choices,
        default=SLAInstanceStatus.ACTIVE,
        db_index=True,
    )
    policy_snapshot = models.JSONField(
        default=dict,
        blank=True,
        help_text="Frozen copy of the policy inputs; the clock is derived from it.",
    )
    started_at = models.DateTimeField()
    first_response_due_at = models.DateTimeField()
    resolution_due_at = models.DateTimeField()
    first_responded_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    paused_at = models.DateTimeField(null=True, blank=True)
    total_paused_seconds = models.PositiveIntegerField(default=0)
    warning_sent_at = models.DateTimeField(null=True, blank=True)
    breached_at = models.DateTimeField(null=True, blank=True)
    first_response_breached = models.BooleanField(default=False)
    resolution_breached = models.BooleanField(default=False)
    last_evaluated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "SLA instance"
        verbose_name_plural = "SLA instances"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "inquiry"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_sla_instance_per_inquiry",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "status"], name="sla_inst_tenant_status_idx"
            ),
            models.Index(
                fields=["tenant", "first_response_due_at"],
                name="sla_inst_fr_due_idx",
            ),
            models.Index(
                fields=["tenant", "resolution_due_at"],
                name="sla_inst_res_due_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"SLA({self.inquiry_id}) [{self.status}]"

    # -- snapshot accessors ------------------------------------------------
    @property
    def timezone_name(self) -> str:
        return (self.policy_snapshot or {}).get("timezone") or "UTC"

    @property
    def tzinfo(self):
        return resolve_timezone(self.timezone_name)

    @property
    def windows(self) -> dict:
        return normalize_windows((self.policy_snapshot or {}).get("schedule"))

    @property
    def holidays(self) -> set:
        return normalize_holidays((self.policy_snapshot or {}).get("holidays"))

    def pauses_on(self, status: str) -> bool:
        return status in set((self.policy_snapshot or {}).get("pause_statuses") or [])

    # -- state predicates --------------------------------------------------
    @property
    def is_active(self) -> bool:
        return self.status == SLAInstanceStatus.ACTIVE

    @property
    def is_paused(self) -> bool:
        return self.status == SLAInstanceStatus.PAUSED

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_SLA_STATUSES

    @property
    def is_breached(self) -> bool:
        return self.first_response_breached or self.resolution_breached

    @property
    def first_response_met(self) -> bool:
        return self.first_responded_at is not None and not self.first_response_breached

    @property
    def resolution_met(self) -> bool:
        return self.resolved_at is not None and not self.resolution_breached


# ---------------------------------------------------------------------------
# Escalation
# ---------------------------------------------------------------------------
class EscalationRule(TenantScopedModel):
    """An ordered reaction to an SLA trigger on a policy."""

    policy = models.ForeignKey(
        SLAPolicy,
        on_delete=models.CASCADE,
        related_name="escalation_rules",
    )
    name = models.CharField(max_length=128, blank=True)
    trigger = models.CharField(
        max_length=32, choices=EscalationTrigger.choices, db_index=True
    )
    order = models.PositiveSmallIntegerField(
        default=1, help_text="Lower runs first within a trigger."
    )
    action = models.CharField(
        max_length=32,
        choices=EscalationAction.choices,
        default=EscalationAction.NOTIFY,
    )
    escalate_to = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Target agent for the REASSIGN action.",
    )
    target_priority = models.ForeignKey(
        "inquiries.InquiryPriority",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="New priority for the RAISE_PRIORITY action.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("trigger", "order")
        verbose_name = "Escalation rule"
        verbose_name_plural = "Escalation rules"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "policy", "trigger", "order"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_escalation_rule_per_policy",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "policy", "trigger"],
                name="esc_rule_tenant_pol_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_trigger_display()} → {self.get_action_display()}"


class EscalationEvent(TenantScopedModel):
    """Append-only record that an escalation rule fired at least once.

    The partial unique constraint on ``(tenant, instance, rule, trigger)`` is
    the **duplicate-escalation guard**: because the row is created with a
    transaction, an overlapping or retried sweep either inserts it once or hits
    the constraint and is treated as an already-handled duplicate.
    """

    instance = models.ForeignKey(
        SLAInstance,
        on_delete=models.CASCADE,
        related_name="escalation_events",
    )
    rule = models.ForeignKey(
        EscalationRule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="events",
    )
    trigger = models.CharField(max_length=32, choices=EscalationTrigger.choices)
    level = models.PositiveSmallIntegerField(default=1)
    action = models.CharField(max_length=32, choices=EscalationAction.choices)
    target_user = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    detail = models.TextField(blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Escalation event"
        verbose_name_plural = "Escalation events"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "instance", "rule", "trigger"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_escalation_event_per_instance_rule",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "instance"], name="esc_evt_tenant_inst_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.trigger} / {self.action} on {self.instance_id}"
