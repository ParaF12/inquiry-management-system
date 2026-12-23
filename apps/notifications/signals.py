"""Domain-event producers for the notifications context.

These receivers translate existing domain signals and model lifecycles into
:class:`~apps.notifications.models.OutboxEvent` rows via
:func:`apps.notifications.events.emit_event`. Because they run inside the
producer's transaction (Django signals fire synchronously), the outbox row is
committed atomically with the domain change — the Transactional Outbox.

All eight canonical events are produced here:

* ``inquiry.created``            — Inquiry post_save(created=True)
* ``inquiry.status_changed``     — Inquiry post_save with a status transition
* ``inquiry.resolved``           — transition into ``resolved``
* ``inquiry.message_added``      — InquiryMessage post_save(created=True)
* ``inquiry.assigned`` /
  ``inquiry.reassigned``         — routing ``agent_assigned`` signal
* ``sla.warning_triggered``      — SLA ``sla_warning`` signal
* ``sla.breached``               — SLA ``sla_breached`` signal
"""

import logging

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from apps.inquiries.models import Inquiry, InquiryStatus
from apps.communications.models import InquiryMessage
from apps.routing.signals import agent_assigned
from apps.sla.signals import sla_breached, sla_warning

from .events import emit_event
from .models import EventType

logger = logging.getLogger(__name__)


def _user_brief(user):
    if user is None:
        return None
    return {"id": str(user.pk), "email": user.email, "full_name": user.full_name}


def _inquiry_payload(inquiry: Inquiry, **extra) -> dict:
    return {
        "inquiry_id": str(inquiry.pk),
        "ticket_number": inquiry.ticket_number,
        "subject": inquiry.subject,
        "status": inquiry.status,
        "customer_name": getattr(inquiry.customer, "name", "") if inquiry.customer_id else "",
        **extra,
    }


# ---------------------------------------------------------------------------
# Inquiry lifecycle
# ---------------------------------------------------------------------------
@receiver(post_save, sender=Inquiry)
def _inquiry_created(sender, instance: Inquiry, created: bool, **kwargs):
    if not created:
        return
    emit_event(
        EventType.INQUIRY_CREATED,
        tenant=instance.tenant,
        aggregate_type="inquiry",
        aggregate_id=instance.pk,
        dedupe_key=f"inquiry.created:{instance.pk}",
        payload=_inquiry_payload(instance, actor=_user_brief(instance.created_by)),
    )


@receiver(post_save, sender=Inquiry)
def _inquiry_status_changed(sender, instance: Inquiry, created: bool, **kwargs):
    if created:
        return
    previous = getattr(instance, "_previous_status", None)
    if previous is None or previous == instance.status:
        return
    payload = _inquiry_payload(
        instance, from_status=previous, to_status=instance.status
    )
    emit_event(
        EventType.INQUIRY_STATUS_CHANGED,
        tenant=instance.tenant,
        aggregate_type="inquiry",
        aggregate_id=instance.pk,
        dedupe_key=f"inquiry.status:{instance.pk}:{previous}:{instance.status}:{instance.updated_at.isoformat()}",
        payload=payload,
    )
    if instance.status == InquiryStatus.RESOLVED:
        emit_event(
            EventType.INQUIRY_RESOLVED,
            tenant=instance.tenant,
            aggregate_type="inquiry",
            aggregate_id=instance.pk,
            dedupe_key=f"inquiry.resolved:{instance.pk}:{instance.updated_at.isoformat()}",
            payload=payload,
        )


# Track the previous status across the save so post_save can diff it.
@receiver(pre_save, sender=Inquiry)
def _stash_previous_status(sender, instance: Inquiry, **kwargs):
    if instance.pk:
        try:
            instance._previous_status = (
                Inquiry.all_objects.filter(pk=instance.pk)
                .values_list("status", flat=True)
                .first()
            )
        except Exception:  # pragma: no cover - defensive
            instance._previous_status = None


# ---------------------------------------------------------------------------
# Conversation
# ---------------------------------------------------------------------------
@receiver(post_save, sender=InquiryMessage)
def _message_added(sender, instance: InquiryMessage, created: bool, **kwargs):
    if not created:
        return
    inquiry = instance.inquiry
    emit_event(
        EventType.INQUIRY_MESSAGE_ADDED,
        tenant=instance.tenant,
        aggregate_type="inquiry",
        aggregate_id=inquiry.pk,
        dedupe_key=f"inquiry.message:{instance.pk}",
        payload={
            **_inquiry_payload(inquiry),
            "message_id": str(instance.pk),
            "message_type": instance.message_type,
            "is_internal": instance.is_internal,
            "sender": _user_brief(instance.sender),
        },
    )


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------
@receiver(agent_assigned)
def _assignment_event(sender, inquiry, agent, previous_agent, strategy, **kwargs):
    emit_event(
        EventType.INQUIRY_REASSIGNED if previous_agent else EventType.INQUIRY_ASSIGNED,
        tenant=inquiry.tenant,
        aggregate_type="inquiry",
        aggregate_id=inquiry.pk,
        dedupe_key=f"inquiry.assign:{inquiry.pk}:{getattr(agent, 'pk', agent)}:{inquiry.updated_at.isoformat()}",
        payload=_inquiry_payload(
            inquiry,
            agent=_user_brief(agent),
            previous_agent=_user_brief(previous_agent),
            strategy=strategy,
        ),
    )


# ---------------------------------------------------------------------------
# SLA
# ---------------------------------------------------------------------------
@receiver(sla_warning)
def _sla_warning_event(sender, instance, inquiry, **kwargs):
    emit_event(
        EventType.SLA_WARNING_TRIGGERED,
        tenant=instance.tenant,
        aggregate_type="sla_instance",
        aggregate_id=instance.pk,
        dedupe_key=f"sla.warning:{instance.pk}",
        payload={
            **_inquiry_payload(inquiry),
            "sla_instance_id": str(instance.pk),
            "policy": getattr(instance.policy, "name", "") if instance.policy_id else "",
        },
    )


@receiver(sla_breached)
def _sla_breached_event(sender, instance, inquiry, trigger, **kwargs):
    emit_event(
        EventType.SLA_BREACHED,
        tenant=instance.tenant,
        aggregate_type="sla_instance",
        aggregate_id=instance.pk,
        dedupe_key=f"sla.breach:{instance.pk}:{trigger}:{instance.breached_at.isoformat() if instance.breached_at else ''}",
        payload={
            **_inquiry_payload(inquiry),
            "sla_instance_id": str(instance.pk),
            "trigger": str(trigger),
            "policy": getattr(instance.policy, "name", "") if instance.policy_id else "",
        },
    )
