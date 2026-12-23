"""Domain events and receivers for the SLA context.

The SLA engine is deliberately decoupled from the contexts that feed it and
from the contexts that react to it:

* **Inbound** — a `post_save` receiver starts the clock when an inquiry is
  created, records the first response when an agent replies (via
  ``communications``), and keeps the clock in step with the inquiry's status
  (pause conditions, resolution).
* **Outbound** — :data:`sla_started`, :data:`sla_paused`, :data:`sla_resumed`,
  :data:`sla_warning`, :data:`sla_breached` and :data:`escalation_triggered`
  are emitted so notifications/reporting can subscribe without the SLA module
  depending on them.

Receivers import the service layer *lazily* (inside the function) to avoid an
import cycle: ``services`` imports the signal objects defined here.
"""

import logging

from django.db.models.signals import post_save
from django.dispatch import Signal, receiver

from apps.communications.models import InquiryMessage, MessageType
from apps.inquiries.models import Inquiry

logger = logging.getLogger(__name__)

#: Fired when a new SLA instance (clock) starts for an inquiry.
sla_started = Signal()
#: Fired when an SLA clock is paused (e.g. the inquiry enters a pause status).
sla_paused = Signal()
#: Fired when a paused SLA clock resumes (deadlines pushed out by paused time).
sla_resumed = Signal()
#: Fired once when an SLA instance crosses its warning threshold.
sla_warning = Signal()
#: Fired when a first-response or resolution deadline is breached.
sla_breached = Signal()
#: Fired when an escalation rule fires (keyword args: instance, rule, trigger,
#: event, action).
escalation_triggered = Signal()


# ---------------------------------------------------------------------------
# Default receivers (observability; safe no-op consumers)
# ---------------------------------------------------------------------------
@receiver(sla_started)
def _log_sla_started(sender, instance, **kwargs):
    logger.info("SLA: started for inquiry %s (due %s).", instance.inquiry_id, instance.resolution_due_at)


@receiver(sla_breached)
def _log_sla_breached(sender, instance, trigger, **kwargs):
    logger.warning("SLA: %s breached on inquiry %s.", trigger, instance.inquiry_id)


@receiver(escalation_triggered)
def _log_escalation(sender, instance, rule, trigger, event, action, **kwargs):
    logger.warning(
        "SLA: escalation '%s' (%s) fired on inquiry %s.",
        getattr(rule, "name", rule),
        trigger,
        instance.inquiry_id,
    )


# ---------------------------------------------------------------------------
# Inbound wiring
# ---------------------------------------------------------------------------
@receiver(post_save, sender=Inquiry)
def _start_clock_on_creation(sender, instance, created, **kwargs):
    """Start the SLA clock the moment an inquiry is raised."""
    if not created:
        return
    from . import services

    services.start_sla(instance)


@receiver(post_save, sender=Inquiry)
def _sync_clock_with_inquiry(sender, instance, created, **kwargs):
    """Apply pause conditions / resolution to an existing clock."""
    if created:
        return
    from . import services

    services.sync_instance_for_inquiry(instance)


@receiver(post_save, sender=InquiryMessage)
def _record_first_response(sender, instance, created, **kwargs):
    """An agent reply is the first response — stop the first-response clock."""
    if not created or instance.message_type != MessageType.AGENT_REPLY:
        return
    from . import services

    services.record_first_response(instance.inquiry, at=instance.created_at)
