"""The SLA engine.

All SLA decisions live here — never in views or models. The public entry points
are:

* :func:`start_sla` — attach a clock to an inquiry (idempotent).
* :func:`pause_sla` / :func:`resume_sla` — pause conditions (working time lost
  while paused pushes the deadlines forward).
* :func:`record_first_response` / :func:`mark_resolved` — stop the clocks.
* :func:`evaluate_instance` — detect warning / first-response / resolution
  breaches for one clock (idempotent).
* :func:`escalate` — fire the policy's escalation rules (deduplicated).

Every write is atomic and idempotent: the same sweep can run twice, and two
overlapping Celery workers cannot double a deadline, emit a duplicate warning
or create a second escalation event. The DB backs this up — a partial unique
constraint allows one live instance per inquiry and one escalation event per
(instance, rule, trigger).
"""

from typing import Dict, List, Optional

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.inquiries.models import Inquiry, InquiryStatus
from apps.tenants.models import Tenant

from . import selectors
from .business_hours import (
    add_business_minutes,
    business_minutes_between,
    normalize_holidays,
    normalize_windows,
    resolve_timezone,
)
from .models import (
    EscalationAction,
    EscalationEvent,
    EscalationRule,
    EscalationTrigger,
    SLAInstance,
    SLAInstanceStatus,
    SLAPolicy,
)
from .signals import (
    escalation_triggered,
    sla_breached,
    sla_paused,
    sla_resumed,
    sla_started,
    sla_warning,
)


class SLAError(ValueError):
    """Base class for SLA domain failures."""


# ---------------------------------------------------------------------------
# Locking helpers
# ---------------------------------------------------------------------------
def _lock_inquiry(inquiry: Inquiry) -> Inquiry:
    """Lock the inquiry row (skipped where ``FOR UPDATE`` is unsupported)."""
    queryset = Inquiry.all_objects.filter(pk=inquiry.pk)
    if connection.features.has_select_for_update:
        queryset = queryset.select_for_update()
    return queryset.first() or inquiry


def _lock_instance(instance: SLAInstance) -> SLAInstance:
    """Lock the SLA instance row and return a freshly-read copy."""
    queryset = SLAInstance.all_objects.filter(pk=instance.pk)
    if connection.features.has_select_for_update:
        queryset = queryset.select_for_update()
    return queryset.first() or instance


# ---------------------------------------------------------------------------
# Policy resolution & deadline arithmetic
# ---------------------------------------------------------------------------
def resolve_policy(tenant: Tenant, inquiry: Inquiry) -> Optional[SLAPolicy]:
    """Pick the SLA policy that governs ``inquiry``.

    Preference order: a policy targeting the inquiry's priority, then the
    tenant-wide default, then any non-priority policy.
    """
    if tenant is None:
        return None
    queryset = (
        SLAPolicy.all_objects.alive()
        .filter(tenant=tenant, is_active=True)
        .select_related("priority", "business_hours", "holiday_calendar")
    )
    if getattr(inquiry, "priority_id", None):
        policy = (
            queryset.filter(priority_id=inquiry.priority_id)
            .order_by("-is_default", "name")
            .first()
        )
        if policy is not None:
            return policy
    policy = (
        queryset.filter(priority__isnull=True, is_default=True)
        .order_by("name")
        .first()
    )
    if policy is not None:
        return policy
    return queryset.filter(priority__isnull=True).order_by("name").first()


def deadlines_from_snapshot(snapshot: dict, start) -> tuple:
    """Compute ``(first_response_due_at, resolution_due_at)`` from a snapshot."""
    tzinfo = resolve_timezone((snapshot or {}).get("timezone"))
    windows = normalize_windows((snapshot or {}).get("schedule"))
    holidays = normalize_holidays((snapshot or {}).get("holidays"))
    first = add_business_minutes(
        start,
        (snapshot or {}).get("first_response_minutes", 0),
        windows=windows,
        holidays=holidays,
        tz=tzinfo,
    )
    resolution = add_business_minutes(
        start,
        (snapshot or {}).get("resolution_minutes", 0),
        windows=windows,
        holidays=holidays,
        tz=tzinfo,
    )
    return first, resolution


# ---------------------------------------------------------------------------
# Starting / cancelling the clock
# ---------------------------------------------------------------------------
@transaction.atomic
def start_sla(
    inquiry: Inquiry, *, policy: Optional[SLAPolicy] = None, start=None
) -> Optional[SLAInstance]:
    """Attach an SLA clock to ``inquiry`` (idempotent — one clock per inquiry)."""
    tenant = inquiry.tenant
    policy = policy or resolve_policy(tenant, inquiry)
    if policy is None:
        return selectors.get_active_instance(inquiry)

    inquiry = _lock_inquiry(inquiry)
    existing = (
        SLAInstance.all_objects.alive()
        .filter(tenant_id=inquiry.tenant_id, inquiry=inquiry)
        .first()
    )
    if existing is not None:
        return existing

    snapshot = policy.snapshot()
    start = start or inquiry.created_at or timezone.now()
    first_due, resolution_due = deadlines_from_snapshot(snapshot, start)
    try:
        instance = SLAInstance.all_objects.create(
            tenant_id=inquiry.tenant_id,
            inquiry=inquiry,
            policy=policy,
            status=SLAInstanceStatus.ACTIVE,
            policy_snapshot=snapshot,
            started_at=start,
            first_response_due_at=first_due,
            resolution_due_at=resolution_due,
        )
    except IntegrityError:  # pragma: no cover - concurrent start guard
        return (
            SLAInstance.all_objects.alive()
            .filter(tenant_id=inquiry.tenant_id, inquiry=inquiry)
            .first()
        )
    sla_started.send(sender=SLAInstance, instance=instance, policy=policy)
    return instance


@transaction.atomic
def cancel_sla(inquiry: Inquiry) -> Optional[SLAInstance]:
    """Cancel the clock (e.g. an invalid/spam inquiry) — no further evaluation."""
    instance = selectors.get_active_instance(inquiry)
    if instance is None:
        return None
    instance = _lock_instance(instance)
    if instance.is_final:
        return instance
    instance.status = SLAInstanceStatus.CANCELLED
    instance.save(update_fields=["status", "updated_at"])
    return instance


# ---------------------------------------------------------------------------
# Pause conditions
# ---------------------------------------------------------------------------
@transaction.atomic
def pause_sla(instance: SLAInstance) -> SLAInstance:
    """Pause a running clock (idempotent)."""
    instance = _lock_instance(instance)
    if instance.status != SLAInstanceStatus.ACTIVE:
        return instance
    instance.status = SLAInstanceStatus.PAUSED
    instance.paused_at = timezone.now()
    instance.save(update_fields=["status", "paused_at", "updated_at"])
    sla_paused.send(sender=SLAInstance, instance=instance, inquiry=instance.inquiry)
    return instance


@transaction.atomic
def resume_sla(instance: SLAInstance) -> SLAInstance:
    """Resume a paused clock, pushing deadlines out by the paused *business* time."""
    instance = _lock_instance(instance)
    if instance.status != SLAInstanceStatus.PAUSED or instance.paused_at is None:
        return instance
    now = timezone.now()
    windows = instance.windows
    holidays = instance.holidays
    tzinfo = instance.tzinfo
    paused_minutes = business_minutes_between(
        instance.paused_at, now, windows=windows, holidays=holidays, tz=tzinfo
    )
    if paused_minutes > 0:
        instance.first_response_due_at = add_business_minutes(
            instance.first_response_due_at,
            paused_minutes,
            windows=windows,
            holidays=holidays,
            tz=tzinfo,
        )
        instance.resolution_due_at = add_business_minutes(
            instance.resolution_due_at,
            paused_minutes,
            windows=windows,
            holidays=holidays,
            tz=tzinfo,
        )
    instance.total_paused_seconds += int((now - instance.paused_at).total_seconds())
    instance.status = SLAInstanceStatus.ACTIVE
    instance.paused_at = None
    instance.save(
        update_fields=[
            "first_response_due_at",
            "resolution_due_at",
            "total_paused_seconds",
            "status",
            "paused_at",
            "updated_at",
        ]
    )
    sla_resumed.send(sender=SLAInstance, instance=instance, inquiry=instance.inquiry)
    return instance


def sync_instance_for_inquiry(inquiry: Inquiry, *, now=None) -> Optional[SLAInstance]:
    """Reconcile a clock with its inquiry's current status.

    Applies the policy's pause conditions and marks resolution — the hook the
    ``post_save`` receiver calls on every inquiry change. Cheap and safe: it
    no-ops when there is no clock or the clock is already final.
    """
    instance = selectors.get_active_instance(inquiry)
    if instance is None or instance.is_final:
        return instance
    now = now or timezone.now()

    status = inquiry.status
    if instance.status == SLAInstanceStatus.ACTIVE and instance.pauses_on(status):
        return pause_sla(instance)
    if instance.status == SLAInstanceStatus.PAUSED and not instance.pauses_on(status):
        instance = resume_sla(instance)

    if (
        status in (InquiryStatus.RESOLVED, InquiryStatus.CLOSED)
        and instance.resolved_at is None
    ):
        return mark_resolved(inquiry, at=inquiry.resolved_at or now)
    return instance


# ---------------------------------------------------------------------------
# Stopping the clocks
# ---------------------------------------------------------------------------
@transaction.atomic
def record_first_response(
    inquiry: Inquiry, *, at=None, actor=None
) -> Optional[SLAInstance]:
    """Stop the first-response clock (idempotent)."""
    instance = selectors.get_active_instance(inquiry)
    if instance is None or instance.first_responded_at is not None:
        return instance
    instance = _lock_instance(instance)
    at = at or timezone.now()
    instance.first_responded_at = at
    if at > instance.first_response_due_at:
        instance.first_response_breached = True
        instance.breached_at = instance.breached_at or at
    instance.save(
        update_fields=[
            "first_responded_at",
            "first_response_breached",
            "breached_at",
            "updated_at",
        ]
    )
    return instance


@transaction.atomic
def mark_resolved(inquiry: Inquiry, *, at=None) -> Optional[SLAInstance]:
    """Stop the resolution clock and settle the instance (idempotent)."""
    instance = selectors.get_active_instance(inquiry)
    if instance is None:
        return None
    instance = _lock_instance(instance)
    if instance.resolved_at is not None:
        return instance

    at = at or timezone.now()
    instance.resolved_at = at
    if at > instance.resolution_due_at:
        instance.resolution_breached = True
        instance.breached_at = instance.breached_at or at
    if instance.first_responded_at is None and at > instance.first_response_due_at:
        instance.first_response_breached = True
        instance.breached_at = instance.breached_at or at

    instance.status = (
        SLAInstanceStatus.BREACHED
        if instance.is_breached
        else SLAInstanceStatus.MET
    )
    instance.save(
        update_fields=[
            "resolved_at",
            "first_response_breached",
            "resolution_breached",
            "breached_at",
            "status",
            "updated_at",
        ]
    )
    return instance


# ---------------------------------------------------------------------------
# Evaluation (warning + breach detection)
# ---------------------------------------------------------------------------
def _in_warning_window(instance: SLAInstance, now) -> bool:
    """True when the nearest open deadline has entered the warning threshold."""
    snapshot = instance.policy_snapshot or {}
    percent = snapshot.get("warning_threshold_percent", 80)
    if not percent or percent <= 0:
        return False
    threshold_fraction = 1 - (percent / 100.0)

    candidates = []
    if instance.first_responded_at is None:
        candidates.append(
            (instance.first_response_due_at, snapshot.get("first_response_minutes", 0))
        )
    if instance.resolved_at is None:
        candidates.append(
            (instance.resolution_due_at, snapshot.get("resolution_minutes", 0))
        )
    if not candidates:
        return False

    due, total = min(candidates, key=lambda item: item[0])
    if total <= 0:
        return False
    remaining = business_minutes_between(
        now, due, windows=instance.windows, holidays=instance.holidays, tz=instance.tzinfo
    )
    if remaining <= 0:
        return False  # already (or about to be) breached — no warning needed
    return remaining <= total * threshold_fraction


@transaction.atomic
def evaluate_instance(instance: SLAInstance, *, now=None) -> Dict:
    """Detect a warning and/or breach for one clock (idempotent).

    Returns a dict of what changed this pass; already-final or already-flagged
    instances produce an empty/``skipped`` result, so re-running the sweep is
    harmless and can never emit a duplicate warning or breach event.
    """
    instance = _lock_instance(instance)
    result = {
        "warning": False,
        "first_response_breach": False,
        "resolution_breach": False,
        "skipped": False,
    }
    if instance.is_final:
        result["skipped"] = True
        return result

    now = now or timezone.now()

    if (
        instance.first_responded_at is None
        and not instance.first_response_breached
        and now > instance.first_response_due_at
    ):
        instance.first_response_breached = True
        instance.breached_at = instance.breached_at or now
        result["first_response_breach"] = True

    if (
        instance.resolved_at is None
        and not instance.resolution_breached
        and now > instance.resolution_due_at
    ):
        instance.resolution_breached = True
        instance.breached_at = instance.breached_at or now
        result["resolution_breach"] = True

    newly_breached = result["first_response_breach"] or result["resolution_breach"]
    if (
        not newly_breached
        and not instance.is_breached
        and instance.warning_sent_at is None
        and instance.status == SLAInstanceStatus.ACTIVE
        and _in_warning_window(instance, now)
    ):
        instance.warning_sent_at = now
        result["warning"] = True

    if instance.is_breached:
        instance.status = SLAInstanceStatus.BREACHED
    instance.last_evaluated_at = now
    instance.save(
        update_fields=[
            "first_response_breached",
            "resolution_breached",
            "breached_at",
            "warning_sent_at",
            "status",
            "last_evaluated_at",
            "updated_at",
        ]
    )

    if result["warning"]:
        sla_warning.send(sender=SLAInstance, instance=instance, inquiry=instance.inquiry)
        escalate(instance, trigger=EscalationTrigger.WARNING)
    if result["first_response_breach"]:
        sla_breached.send(
            sender=SLAInstance,
            instance=instance,
            trigger=EscalationTrigger.FIRST_RESPONSE_BREACH,
            inquiry=instance.inquiry,
        )
        escalate(instance, trigger=EscalationTrigger.FIRST_RESPONSE_BREACH)
    if result["resolution_breach"]:
        sla_breached.send(
            sender=SLAInstance,
            instance=instance,
            trigger=EscalationTrigger.RESOLUTION_BREACH,
            inquiry=instance.inquiry,
        )
        escalate(instance, trigger=EscalationTrigger.RESOLUTION_BREACH)
    return result


# ---------------------------------------------------------------------------
# Escalation
# ---------------------------------------------------------------------------
def _escalate_status(inquiry: Inquiry) -> None:
    """Move an inquiry to ESCALATED when the state machine permits it."""
    from apps.inquiries import services as inquiry_services

    if inquiry.status == InquiryStatus.ESCALATED:
        return
    if not inquiry_services.is_transition_allowed(
        inquiry.status, InquiryStatus.ESCALATED
    ):
        return
    inquiry_services.update_inquiry(
        inquiry,
        status=InquiryStatus.ESCALATED,
        note="Escalated by SLA policy.",
    )


def _reassign(inquiry: Inquiry, user) -> None:
    """Reassign via the routing engine, falling back to a direct set."""
    from apps.routing import services as routing_services

    try:
        routing_services.assign_inquiry(
            inquiry, agent=user, note="Reassigned by SLA policy."
        )
    except routing_services.AssignmentError:
        inquiry.assigned_agent = user
        inquiry.save(update_fields=["assigned_agent", "updated_at"])


def _apply_action(instance: SLAInstance, rule: EscalationRule) -> str:
    """Perform the rule's action and return a short human-readable detail."""
    inquiry = instance.inquiry
    if rule.action == EscalationAction.ESCALATE_STATUS:
        _escalate_status(inquiry)
        return "Inquiry moved to escalated."
    if rule.action == EscalationAction.REASSIGN and rule.escalate_to_id:
        _reassign(inquiry, rule.escalate_to)
        return f"Reassigned to user {rule.escalate_to_id}."
    if rule.action == EscalationAction.RAISE_PRIORITY and rule.target_priority_id:
        inquiry.priority = rule.target_priority
        inquiry.save(update_fields=["priority", "updated_at"])
        return f"Priority raised to {rule.target_priority_id}."
    return "Notification emitted."


def _fire_rule(
    instance: SLAInstance, rule: EscalationRule, trigger: str
) -> Optional[EscalationEvent]:
    """Fire one rule once, returning the event (or ``None`` if already fired)."""
    already = EscalationEvent.all_objects.alive().filter(
        tenant_id=instance.tenant_id, instance=instance, rule=rule, trigger=trigger
    )
    if already.exists():
        return None  # duplicate escalation prevented

    detail = _apply_action(instance, rule)
    try:
        event = EscalationEvent.all_objects.create(
            tenant_id=instance.tenant_id,
            instance=instance,
            rule=rule,
            trigger=trigger,
            level=rule.order,
            action=rule.action,
            target_user=rule.escalate_to,
            detail=detail,
        )
    except IntegrityError:  # pragma: no cover - concurrent sweep guard
        return None
    escalation_triggered.send(
        sender=EscalationEvent,
        instance=instance,
        rule=rule,
        trigger=trigger,
        event=event,
        action=rule.action,
    )
    return event


@transaction.atomic
def escalate(
    instance: SLAInstance, *, trigger: str, now=None
) -> List[EscalationEvent]:
    """Fire every active rule attached to ``instance``'s policy for ``trigger``."""
    policy = instance.policy
    if policy is None:
        return []
    rules = (
        EscalationRule.all_objects.alive()
        .filter(
            tenant_id=instance.tenant_id,
            policy=policy,
            trigger=trigger,
            is_active=True,
        )
        .select_related("escalate_to", "target_priority")
        .order_by("order")
    )
    events = []
    for rule in rules:
        event = _fire_rule(instance, rule, trigger)
        if event is not None:
            events.append(event)
    return events
