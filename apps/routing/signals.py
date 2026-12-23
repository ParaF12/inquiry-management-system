"""Domain events emitted by the routing & assignment engine.

The routing context is deliberately decoupled from whatever consumes an
assignment (notifications, audit, SLA timers, …). When the engine commits an
assignment it fires :data:`agent_assigned`; interested modules subscribe with
``receiver`` (see ``apps/notifications`` when it lands). A default receiver logs
the event so the wiring is observable today without any consumer.

Emitted against the *transaction* — a receiver therefore sees a consistent,
post-commit view, and the whole assignment (history + signal) is rolled back
together if the surrounding atomic block fails.
"""

import logging

from django.dispatch import Signal, receiver

logger = logging.getLogger(__name__)

#: Fired when an inquiry is assigned or reassigned to an agent.
#:
#: Keyword arguments:
#:     inquiry: the :class:`~apps.inquiries.models.Inquiry` that was assigned.
#:     agent: the ``accounts.User`` now responsible.
#:     previous_agent: the previously responsible user (or ``None``).
#:     strategy: the :class:`~apps.routing.models.AssignmentStrategy` used.
#:     actor: the user who performed the assignment (or ``None`` for the engine).
#:     assignment: the created :class:`~apps.routing.models.AssignmentHistory`.
agent_assigned = Signal()


@receiver(agent_assigned)
def _log_agent_assignment(sender, inquiry, agent, previous_agent, strategy, **kwargs):
    """Default receiver: log the event (no-op consumer, safe to keep)."""
    logger.info(
        "Routing: inquiry %s assigned to agent %s (strategy=%s, previous=%s).",
        getattr(inquiry, "ticket_number", inquiry.pk),
        getattr(agent, "pk", agent),
        strategy,
        getattr(previous_agent, "pk", previous_agent),
    )
