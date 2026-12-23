"""Routing & assignment models for the ``routing`` bounded context.

This module owns everything about **who works on an inquiry**:

* :class:`AgentProfile` — a tenant member's routing identity: availability
  status, workload ceiling, spoken languages and (optionally) a routing
  department.
* :class:`AgentSkill` — the skills an agent holds; consumed by skill-based
  routing.
* :class:`AgentAvailability` — recurring weekly availability windows used to
  decide whether an agent is reachable *right now*.
* :class:`AssignmentHistory` — an append-only audit trail of every assignment
  and reassignment, with at most **one current assignment per inquiry**
  (enforced by a partial unique constraint, so duplicates are impossible even
  under concurrency).

The organisational ``Department`` is **reused** from ``apps.tenants`` (an
agent's routing department is seeded from their membership) rather than being
duplicated here. The assignment *engine* itself lives in ``services`` — models
only declare data and invariants.
"""

from django.db import models
from django.db.models import F, Q, UniqueConstraint

from apps.tenants.models import TenantScopedModel


class AgentStatus(models.TextChoices):
    """An agent's live presence, as far as routing is concerned."""

    AVAILABLE = "available", "Available"
    BUSY = "busy", "Busy"
    AWAY = "away", "Away"
    OFFLINE = "offline", "Offline"


class AssignmentStrategy(models.TextChoices):
    """The strategies the assignment engine can apply."""

    MANUAL = "manual", "Manual"
    ROUND_ROBIN = "round_robin", "Round Robin"
    LEAST_WORKLOAD = "least_workload", "Least Workload"
    SKILL_BASED = "skill_based", "Skill-Based"


class SkillProficiency(models.IntegerChoices):
    """How good an agent is at a skill (drives skill-based scoring)."""

    NOVICE = 1, "Novice"
    BASIC = 2, "Basic"
    COMPETENT = 3, "Competent"
    ADVANCED = 4, "Advanced"
    EXPERT = 5, "Expert"


#: ``datetime.date.weekday()`` convention: Monday = 0 … Sunday = 6.
WEEKDAY_CHOICES = (
    (0, "Monday"),
    (1, "Tuesday"),
    (2, "Wednesday"),
    (3, "Thursday"),
    (4, "Friday"),
    (5, "Saturday"),
    (6, "Sunday"),
)


class AgentProfile(TenantScopedModel):
    """A tenant member's routing profile (one per member per tenant)."""

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="agent_profiles",
    )
    department = models.ForeignKey(
        "tenants.Department",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="agent_profiles",
        help_text="Routing department; defaults to the member's department.",
    )
    display_name = models.CharField(max_length=255, blank=True)
    status = models.CharField(
        max_length=16,
        choices=AgentStatus.choices,
        default=AgentStatus.AVAILABLE,
        db_index=True,
    )
    max_concurrent_inquiries = models.PositiveSmallIntegerField(
        default=5,
        help_text="Workload ceiling: an agent is 'at capacity' at this count.",
    )
    languages = models.JSONField(
        default=list,
        blank=True,
        help_text="ISO language codes this agent can handle (e.g. ['en', 'my']).",
    )
    accepts_auto_assignment = models.BooleanField(
        default=True,
        help_text="When false the agent is excluded from automatic routing.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("created_at",)
        verbose_name = "Agent profile"
        verbose_name_plural = "Agent profiles"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "user"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_agent_profile_per_tenant_user",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "status"], name="agent_tenant_status_idx"
            ),
        ]

    def __str__(self) -> str:
        return self.display_name or str(self.user_id)

    @property
    def is_available(self) -> bool:
        """True when the agent is active and currently marked available."""
        return self.is_active and self.status == AgentStatus.AVAILABLE

    @property
    def skill_codes(self) -> set:
        return set(self.skills.values_list("code", flat=True))

    def speaks(self, language) -> bool:
        """True when the agent advertises ``language`` (blank = unconstrained)."""
        if not language:
            return True
        return language.lower() in {str(code).lower() for code in (self.languages or [])}


class AgentSkill(TenantScopedModel):
    """A skill held by an agent (e.g. ``billing``, ``lang:en``, ``refund``)."""

    agent = models.ForeignKey(
        AgentProfile, on_delete=models.CASCADE, related_name="skills"
    )
    code = models.SlugField(max_length=64)
    name = models.CharField(max_length=128, blank=True)
    proficiency = models.PositiveSmallIntegerField(
        choices=SkillProficiency.choices, default=SkillProficiency.NOVICE
    )

    class Meta:
        ordering = ("code",)
        verbose_name = "Agent skill"
        verbose_name_plural = "Agent skills"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "agent", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_agent_skill_per_agent",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "code"], name="skill_tenant_code_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.agent_id}:{self.code} ({self.proficiency})"


class AgentAvailability(TenantScopedModel):
    """A recurring weekly availability window for an agent.

    An agent with **no** windows is treated as always available (subject to
    their live :class:`AgentProfile` status); once any window is defined the
    agent is only reachable inside one of them.
    """

    agent = models.ForeignKey(
        AgentProfile, on_delete=models.CASCADE, related_name="availability_windows"
    )
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("weekday", "start_time")
        verbose_name = "Agent availability"
        verbose_name_plural = "Agent availability"
        constraints = [
            models.CheckConstraint(
                check=Q(end_time__gt=F("start_time")),
                name="agent_avail_end_after_start",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "agent", "weekday"],
                name="avail_tenant_agent_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.agent_id} {self.get_weekday_display()} {self.start_time}-{self.end_time}"


class AssignmentHistory(TenantScopedModel):
    """An append-only record of one assignment (or reassignment).

    ``is_current`` marks the effective assignment; the partial unique
    constraint ``uniq_current_assignment_per_inquiry`` guarantees a single
    current assignment per inquiry — this is the database-level guard against
    duplicate assignments.
    """

    inquiry = models.ForeignKey(
        "inquiries.Inquiry",
        on_delete=models.CASCADE,
        related_name="assignment_history",
    )
    agent = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assignment_history",
    )
    previous_agent = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    assigned_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    strategy = models.CharField(
        max_length=32, choices=AssignmentStrategy.choices
    )
    is_current = models.BooleanField(default=True, db_index=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Assignment history"
        verbose_name_plural = "Assignment history"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "inquiry"],
                condition=Q(is_current=True, deleted_at__isnull=True),
                name="uniq_current_assignment_per_inquiry",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "inquiry"], name="assign_tenant_inq_idx"
            ),
            models.Index(
                fields=["tenant", "agent", "is_current"],
                name="assign_tenant_agent_idx",
            ),
            # Supports round-robin's "least recently assigned" ordering.
            models.Index(
                fields=["tenant", "agent", "created_at"],
                name="assign_tenant_agent_time_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.inquiry_id} → {self.agent_id} ({self.strategy})"
