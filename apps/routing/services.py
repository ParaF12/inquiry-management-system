"""The routing & assignment engine.

All assignment decisions live here — never in views. The public entry points
are :func:`assign_inquiry` (manual), :func:`reassign_inquiry` (manual
reassignment) and :func:`auto_assign_inquiry` (Round Robin / Least Workload /
Skill-Based). Every one of them funnels into :func:`_commit_assignment`, so the
invariants below hold no matter which strategy was chosen:

* **Atomic** — the history row and the ``inquiry.assigned_agent`` update are
  wrapped in a single :func:`~django.db.transaction.atomic` block.
* **Concurrency-safe** — the inquiry row is locked with ``SELECT … FOR UPDATE``
  (where the backend supports it) before the current assignment is inspected, so
  two racing requests serialise instead of both winning.
* **No duplicates** — at most one ``is_current`` history row per inquiry is
  allowed (a partial unique constraint backs this up at the database level); an
  attempt to re-assign the same agent in place raises :class:`AlreadyAssigned`.
* **Complete audit trail** — every assignment and reassignment appends a
  :class:`~apps.routing.models.AssignmentHistory` row with the strategy,
  actor and previous agent.
* **Evented** — the :data:`apps.routing.signals.agent_assigned` signal is fired
  so other contexts (notifications, SLA) can react without coupling.
"""

from collections import defaultdict
from datetime import datetime, timezone as dt_timezone
from typing import Dict, Iterable, List, Optional

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.inquiries.models import Inquiry
from apps.tenants.models import Tenant
from apps.tenants.selectors import get_active_membership

from . import selectors
from .models import (
    AgentAvailability,
    AgentProfile,
    AgentSkill,
    AssignmentHistory,
    AssignmentStrategy,
)
from .signals import agent_assigned


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class AssignmentError(ValueError):
    """Base class for routing/assignment failures (surfaced as HTTP 400)."""


class NoEligibleAgent(AssignmentError):
    """Raised when no agent satisfies the strategy's constraints."""


class AlreadyAssigned(AssignmentError):
    """Raised when an inquiry already carries the requested current assignment."""


#: Sort sentinel so an agent who has never been assigned sorts *before* any
#: agent with a real timestamp (round-robin fairness).
_EPOCH = datetime(1970, 1, 1, tzinfo=dt_timezone.utc)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _actor_id(actor):
    """Return a user id for ``actor`` when it is an authenticated user."""
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None
    return actor.pk


def _lock_inquiry(inquiry: Inquiry) -> Inquiry:
    """Lock the inquiry row and return a freshly-read instance.

    ``SELECT … FOR UPDATE`` is unsupported on the SQLite fallback; there the
    lock is skipped (SQLite serialises writers, and the partial unique
    constraint still prevents duplicate *current* assignments).
    """
    queryset = Inquiry.all_objects.filter(pk=inquiry.pk)
    if connection.features.has_select_for_update:
        queryset = queryset.select_for_update()
    return queryset.first() or inquiry


def _flip_current(inquiry: Inquiry) -> None:
    """Clear the ``is_current`` flag on any existing assignment for ``inquiry``."""
    AssignmentHistory.all_objects.filter(
        tenant_id=inquiry.tenant_id, inquiry=inquiry, is_current=True
    ).update(is_current=False)


def _assert_membership(agent_user, tenant: Tenant) -> None:
    """Guarantee the agent is an active member of ``tenant`` before assigning."""
    if agent_user is None:
        raise AssignmentError("An agent must be provided.")
    if get_active_membership(agent_user, tenant) is None:
        raise AssignmentError("Agent must be an active member of the tenant.")


# ---------------------------------------------------------------------------
# The single write path
# ---------------------------------------------------------------------------
@transaction.atomic
def _commit_assignment(
    inquiry: Inquiry,
    *,
    agent_user,
    strategy: str,
    actor=None,
    note: str = "",
    allow_same_agent: bool = False,
) -> AssignmentHistory:
    """Record an assignment of ``inquiry`` to ``agent_user`` atomically."""
    inquiry = _lock_inquiry(inquiry)
    tenant = inquiry.tenant
    _assert_membership(agent_user, tenant)

    existing = (
        AssignmentHistory.all_objects.filter(
            tenant_id=inquiry.tenant_id, inquiry=inquiry, is_current=True
        )
        .select_related("agent")
        .first()
    )
    previous_agent = existing.agent if existing else inquiry.assigned_agent

    if (
        existing is not None
        and existing.agent_id == agent_user.pk
        and not allow_same_agent
    ):
        raise AlreadyAssigned(
            "This inquiry is already assigned to that agent."
        )

    _flip_current(inquiry)
    try:
        history = AssignmentHistory.all_objects.create(
            tenant_id=inquiry.tenant_id,
            inquiry=inquiry,
            agent=agent_user,
            previous_agent=previous_agent,
            assigned_by_id=_actor_id(actor),
            strategy=strategy,
            is_current=True,
            note=note,
        )
    except IntegrityError as exc:  # pragma: no cover - defensive (unique guard)
        raise AlreadyAssigned(
            "This inquiry already has a current assignment."
        ) from exc

    inquiry.assigned_agent = agent_user
    inquiry.save(update_fields=["assigned_agent", "updated_at"])

    agent_assigned.send(
        sender=AssignmentHistory,
        inquiry=inquiry,
        agent=agent_user,
        previous_agent=previous_agent,
        strategy=strategy,
        actor=actor,
        assignment=history,
    )
    return history


# ---------------------------------------------------------------------------
# Manual assignment / reassignment
# ---------------------------------------------------------------------------
@transaction.atomic
def assign_inquiry(
    inquiry: Inquiry, *, agent, actor=None, note: str = ""
) -> AssignmentHistory:
    """Manually assign ``inquiry`` to ``agent`` (a tenant member)."""
    return _commit_assignment(
        inquiry,
        agent_user=agent,
        strategy=AssignmentStrategy.MANUAL,
        actor=actor,
        note=note,
    )


@transaction.atomic
def reassign_inquiry(
    inquiry: Inquiry, *, agent, actor=None, note: str = ""
) -> AssignmentHistory:
    """Move an already-assigned inquiry to a different agent.

    Unlike :func:`assign_inquiry`, a reassignment requires an existing current
    assignment, and assigning the same agent again is a no-op error.
    """
    current = selectors.current_assignment(inquiry)
    if current is None:
        raise AssignmentError(
            "Inquiry is not assigned; use assign rather than reassign."
        )
    return _commit_assignment(
        inquiry,
        agent_user=agent,
        strategy=AssignmentStrategy.MANUAL,
        actor=actor,
        note=note or "Manually reassigned.",
    )


# ---------------------------------------------------------------------------
# Strategy selection
# ---------------------------------------------------------------------------
def _required_skill_codes(inquiry: Inquiry) -> set:
    """Skill codes an agent should hold for ``inquiry`` (from its category)."""
    codes = set()
    category = inquiry.category
    if category is not None and category.code:
        codes.add(category.code.lower())
    return codes


def _skill_map(tenant: Tenant, user_ids: Iterable) -> Dict:
    """Map ``agent_user_id -> {skill_code: proficiency}`` for the given agents."""
    ids = [uid for uid in user_ids if uid]
    if not ids:
        return {}
    rows = AgentSkill.all_objects.filter(
        tenant=tenant, deleted_at__isnull=True, agent__user_id__in=ids
    ).values("agent__user_id", "code", "proficiency")
    mapping = defaultdict(dict)
    for row in rows:
        mapping[row["agent__user_id"]][row["code"].lower()] = row["proficiency"]
    return mapping


class _CandidatePool:
    """The eligible agents for a strategy plus the ranking inputs."""

    def __init__(self, inquiry: Inquiry, tenant: Tenant):
        self.tenant = tenant
        profiles: List[AgentProfile] = list(
            selectors.eligible_agent_profiles(inquiry, tenant=tenant)
        )
        self.workload = selectors.workload_map(tenant)
        self.last_assigned = selectors.last_assignment_map(tenant)
        now = timezone.now()
        language = inquiry.language
        self.agents: List[AgentProfile] = [
            profile
            for profile in profiles
            if profile.user_id
            and profile.speaks(language)
            and self.workload.get(profile.user_id, 0)
            < profile.max_concurrent_inquiries
            and selectors.is_within_availability(profile, now)
        ]

    def workload_of(self, profile: AgentProfile) -> int:
        return self.workload.get(profile.user_id, 0)

    def _rr_key(self, profile: AgentProfile):
        """Never-assigned agents first, then least-recently assigned, then id."""
        stamp = self.last_assigned.get(profile.user_id)
        return (stamp is not None, stamp or _EPOCH, str(profile.id))

    def round_robin(self) -> AgentProfile:
        if not self.agents:
            raise NoEligibleAgent(
                "No eligible agent is available for round-robin assignment."
            )
        return min(self.agents, key=self._rr_key)

    def least_workload(self) -> AgentProfile:
        if not self.agents:
            raise NoEligibleAgent(
                "No eligible agent is available for workload-based assignment."
            )
        return min(
            self.agents,
            key=lambda p: (self.workload_of(p), *self._rr_key(p)),
        )

    def skill_based(self, inquiry: Inquiry) -> AgentProfile:
        if not self.agents:
            raise NoEligibleAgent(
                "No eligible agent is available for skill-based assignment."
            )
        required = _required_skill_codes(inquiry)
        skills = _skill_map(self.tenant, [p.user_id for p in self.agents])

        def score(profile: AgentProfile) -> int:
            held = skills.get(profile.user_id, {})
            return sum(
                proficiency
                for code, proficiency in held.items()
                if code in required
            )

        # Highest skill score wins; tie-break by least workload, then
        # round-robin fairness, then a stable id.
        return min(
            self.agents,
            key=lambda p: (-score(p), self.workload_of(p), *self._rr_key(p)),
        )


def _select_agent(inquiry: Inquiry, strategy: str, tenant: Tenant) -> AgentProfile:
    """Resolve the winning agent profile for ``strategy``."""
    pool = _CandidatePool(inquiry, tenant)
    if strategy == AssignmentStrategy.ROUND_ROBIN:
        return pool.round_robin()
    if strategy == AssignmentStrategy.LEAST_WORKLOAD:
        return pool.least_workload()
    if strategy == AssignmentStrategy.SKILL_BASED:
        return pool.skill_based(inquiry)
    raise AssignmentError(f"Unsupported automatic strategy '{strategy}'.")


@transaction.atomic
def auto_assign_inquiry(
    inquiry: Inquiry,
    *,
    strategy: str,
    actor=None,
    note: str = "",
) -> AssignmentHistory:
    """Assign ``inquiry`` using an automatic strategy (Round Robin, …)."""
    if strategy == AssignmentStrategy.MANUAL:
        raise AssignmentError(
            "Manual assignment requires an explicit agent; use assign_inquiry."
        )
    tenant = inquiry.tenant
    profile = _select_agent(inquiry, strategy, tenant)
    return _commit_assignment(
        inquiry,
        agent_user=profile.user,
        strategy=strategy,
        actor=actor,
        note=note,
    )


@transaction.atomic
def assign(
    inquiry: Inquiry,
    *,
    strategy: str = AssignmentStrategy.MANUAL,
    agent=None,
    actor=None,
    note: str = "",
) -> AssignmentHistory:
    """Unified entry point used by the API.

    Routes to :func:`assign_inquiry` for MANUAL (an agent is required) and to
    :func:`auto_assign_inquiry` for every automatic strategy.
    """
    if strategy == AssignmentStrategy.MANUAL:
        if agent is None:
            raise AssignmentError("Manual assignment requires an agent.")
        return assign_inquiry(inquiry, agent=agent, actor=actor, note=note)
    return auto_assign_inquiry(
        inquiry, strategy=strategy, actor=actor, note=note
    )


# ---------------------------------------------------------------------------
# Configuration services (profiles, skills, availability)
# ---------------------------------------------------------------------------
@transaction.atomic
def create_agent_profile(
    *,
    tenant: Tenant,
    user,
    department=None,
    display_name: str = "",
    status: str = "",
    max_concurrent_inquiries: int = 5,
    languages: Optional[list] = None,
    accepts_auto_assignment: bool = True,
    is_active: bool = True,
) -> AgentProfile:
    """Create (or revive) an agent's routing profile."""
    profile = AgentProfile.all_objects.filter(
        tenant=tenant, user=user, deleted_at__isnull=True
    ).first()
    if profile is None:
        profile = AgentProfile(
            tenant=tenant, user=user, department=department
        )
    if department is not None:
        profile.department = department
    profile.display_name = display_name
    if status:
        profile.status = status
    profile.max_concurrent_inquiries = max_concurrent_inquiries
    profile.languages = languages or []
    profile.accepts_auto_assignment = accepts_auto_assignment
    profile.is_active = is_active
    profile.save()
    return profile


@transaction.atomic
def create_agent_skill(
    *, tenant: Tenant, agent: AgentProfile, code: str, name: str = "", proficiency: int = 1
) -> AgentSkill:
    skill = AgentSkill.all_objects.filter(
        tenant=tenant, agent=agent, code=code, deleted_at__isnull=True
    ).first()
    if skill is None:
        skill = AgentSkill(tenant=tenant, agent=agent, code=code)
    skill.name = name
    skill.proficiency = proficiency
    skill.save()
    return skill


@transaction.atomic
def create_agent_availability(
    *,
    tenant: Tenant,
    agent: AgentProfile,
    weekday: int,
    start_time,
    end_time,
    is_active: bool = True,
) -> AgentAvailability:
    availability = AgentAvailability(
        tenant=tenant,
        agent=agent,
        weekday=weekday,
        start_time=start_time,
        end_time=end_time,
        is_active=is_active,
    )
    availability.save()
    return availability
