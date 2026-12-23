"""Transactional Outbox emission.

Producers call :func:`emit_event` **inside the same DB transaction** as the
domain change. The outbox row and the domain write commit or roll back
together, so "the change happened" and "the event will be delivered" can never
diverge — the guarantee the Transactional Outbox pattern exists for.

``dedupe_key`` makes emission idempotent: emitting the same logical event
twice (e.g. a retried request) yields one row, enforced by the
``uniq_active_outbox_dedupe_key`` partial unique constraint.
"""

import logging
from datetime import timedelta
from typing import Optional

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import EventType, OutboxEvent, OutboxStatus

logger = logging.getLogger(__name__)


def emit_event(
    event_type: str,
    *,
    tenant,
    aggregate_type: str = "",
    aggregate_id=None,
    payload: Optional[dict] = None,
    dedupe_key: str = "",
    available_at=None,
) -> Optional[OutboxEvent]:
    """Record a domain event in the outbox (call inside the producer's transaction).

    Returns the created :class:`OutboxEvent`, or ``None`` when the event was a
    duplicate (``dedupe_key`` already present) — callers can treat both as
    success.
    """
    if isinstance(event_type, EventType):
        event_type = event_type.value

    def _create() -> OutboxEvent:
        return OutboxEvent.all_objects.create(
            tenant=tenant,
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=payload or {},
            dedupe_key=dedupe_key,
            status=OutboxStatus.PENDING,
            available_at=available_at or timezone.now(),
            occurred_at=timezone.now(),
        )

    if dedupe_key:
        # Fast path inside a savepoint: a duplicate is a no-op, not an error.
        try:
            with transaction.atomic():
                return _create()
        except IntegrityError:
            logger.debug("Outbox dedupe hit for %s (%s); skipping.", event_type, dedupe_key)
            return None
    return _create()


def schedule_retry(event: OutboxEvent, *, error: str, base_seconds: int = 30) -> None:
    """Mark an event retryable: back to PENDING with exponential backoff.

    ``attempts`` was already incremented by the dispatcher; once it reaches
    ``max_attempts`` the event is parked as ``DEAD`` (dead-letter) instead.
    """
    event.last_error = (error or "")[:4000]
    if event.attempts >= event.max_attempts:
        event.status = OutboxStatus.DEAD
        event.save(update_fields=["status", "last_error", "updated_at"])
        logger.error("Outbox event %s dead-lettered after %s attempts.", event.pk, event.attempts)
        return
    event.status = OutboxStatus.PENDING
    backoff = base_seconds * (2 ** max(event.attempts - 1, 0))
    event.available_at = timezone.now() + timedelta(seconds=backoff)
    event.save(update_fields=["status", "available_at", "last_error", "updated_at"])
