"""Celery tasks for the notification pipeline.

Two tasks implement the reliable-delivery loop:

* :func:`relay_outbox_events` — the **publisher** half of the Transactional
  Outbox. Runs on Celery Beat, claims due ``PENDING`` rows with
  ``SELECT … FOR UPDATE SKIP LOCKED`` (safe under overlapping workers), marks
  them ``DISPATCHED`` and hands each to :func:`process_outbox_event` on the
  broker (RabbitMQ). A publish failure reschedules the row with backoff.

* :func:`process_outbox_event` — the **consumer**. Delivers the event's
  notifications (in-app + email) idempotently. Transient failures retry with
  exponential backoff (``retry_backoff``); after ``max_retries`` the task gives
  up and the outbox row is parked ``DEAD`` for operator attention.
"""

import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from .events import schedule_retry
from .models import OutboxEvent, OutboxStatus
from .services import process_event

logger = logging.getLogger(__name__)

#: How many outbox rows one relay tick will dispatch.
RELAY_BATCH_SIZE = 100


@shared_task(name="notifications.relay_outbox_events", ignore_result=True)
def relay_outbox_events() -> dict:
    """Publish due outbox rows to the broker. Idempotent & concurrency-safe."""
    now = timezone.now()
    dispatched = 0
    failed = 0

    # Claim a batch atomically; SKIP LOCKED lets overlapping relays coexist.
    with transaction.atomic():
        due_ids = list(
            OutboxEvent.all_objects.select_for_update(skip_locked=True)
            .filter(status=OutboxStatus.PENDING, available_at__lte=now)
            .order_by("available_at")
            .values_list("pk", flat=True)[:RELAY_BATCH_SIZE]
        )
        if not due_ids:
            return {"dispatched": 0}
        OutboxEvent.all_objects.filter(pk__in=due_ids).update(
            status=OutboxStatus.DISPATCHED
        )

    for event_id in due_ids:
        try:
            process_outbox_event.delay(str(event_id))
            dispatched += 1
        except Exception as exc:  # noqa: BLE001 - broker publish failed
            logger.exception("Outbox relay: publish failed for %s", event_id)
            event = OutboxEvent.all_objects.filter(pk=event_id).first()
            if event is not None:
                event.attempts += 1
                event.last_error = f"relay publish: {exc}"[:4000]
                if event.attempts >= event.max_attempts:
                    event.status = OutboxStatus.DEAD
                else:
                    # Back to PENDING so the next relay tick retries the publish.
                    event.status = OutboxStatus.PENDING
                    event.available_at = timezone.now()
                event.save(
                    update_fields=[
                        "status",
                        "attempts",
                        "available_at",
                        "last_error",
                        "updated_at",
                    ]
                )
            failed += 1

    return {"dispatched": dispatched, "failed": failed}


@shared_task(
    name="notifications.process_outbox_event",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,          # exponential: 1s, 2s, 4s, …
    retry_backoff_max=600,       # cap at 10 minutes
    retry_jitter=True,
    max_retries=4,
    acks_late=True,
)
def process_outbox_event(self, event_id: str) -> dict:
    """Deliver one outbox event. Retries transient failures; dead-letters at max."""
    event = (
        OutboxEvent.all_objects.select_related("tenant")
        .filter(pk=event_id)
        .first()
    )
    if event is None:
        logger.warning("process_outbox_event: event %s not found", event_id)
        return {"status": "missing"}

    # Already delivered (duplicate dispatch / replay) — idempotent no-op.
    if event.status == OutboxStatus.PROCESSED:
        return {"status": "already_processed"}

    try:
        stats = process_event(event)
    except Exception as exc:
        event.attempts += 1
        if self.request.retries >= self.max_retries:
            event.status = OutboxStatus.DEAD
            event.last_error = str(exc)[:4000]
            event.save(update_fields=["status", "attempts", "last_error", "updated_at"])
            logger.error("Outbox event %s dead-lettered: %s", event_id, exc)
            return {"status": "dead", "error": str(exc)}
        schedule_retry(event, error=str(exc))
        # Re-raise so Celery applies its own backoff retry as well.
        raise self.retry(exc=exc)

    return {"status": "processed", **stats}
