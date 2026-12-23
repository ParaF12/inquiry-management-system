"""Event-driven notification models for the ``notifications`` context.

This module delivers the durable backbone of the **event-driven notification
system**:

* :class:`OutboxEvent` — the **Transactional Outbox**. Business transactions
  write an outbox row in the *same* transaction as the domain change, so a
  database write and "the event will be published" can never diverge. A Celery
  Beat relay is the only publisher: it picks up rows that are due, publishes
  them to the broker (RabbitMQ via Celery) and records the outcome.
* :class:`Notification` — an **in-app** notification for a recipient.
* :class:`NotificationDelivery` — the per-``(event, recipient, channel)``
  **delivery ledger** (email / in-app) that doubles as the **idempotency guard**
  and the notification history.
* :class:`NotificationPreference` — per-user channel opt-in/out (per event type
  or a tenant-wide default).
* :class:`NotificationTemplate` — per-tenant subject/body overrides for an
  event type.

Everything is tenant-scoped via :class:`~apps.tenants.models.TenantScopedModel`
so the same isolation guarantees as the rest of the platform apply, and every
"at most once" rule is a **partial unique constraint** so a retried or
overlapping worker cannot double-emit.
"""

from django.db import models
from django.db.models import Q, UniqueConstraint

from apps.tenants.models import TenantScopedModel


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------
class EventType(models.TextChoices):
    """The domain events this context consumes and fans out as notifications.

    The eight canonical events of the system. Producers never depend on this
    module — they emit a Django signal / write the outbox row; the mapping from
    an event to a notification lives entirely here.
    """

    INQUIRY_CREATED = "inquiry.created", "Inquiry Created"
    INQUIRY_ASSIGNED = "inquiry.assigned", "Inquiry Assigned"
    INQUIRY_REASSIGNED = "inquiry.reassigned", "Inquiry Reassigned"
    INQUIRY_STATUS_CHANGED = "inquiry.status_changed", "Inquiry Status Changed"
    INQUIRY_MESSAGE_ADDED = "inquiry.message_added", "Inquiry Message Added"
    SLA_WARNING_TRIGGERED = "sla.warning_triggered", "SLA Warning Triggered"
    SLA_BREACHED = "sla.breached", "SLA Breached"
    INQUIRY_RESOLVED = "inquiry.resolved", "Inquiry Resolved"


class OutboxStatus(models.TextChoices):
    """Lifecycle of an outbox row (the publication state machine)."""

    PENDING = "pending", "Pending"
    DISPATCHED = "dispatched", "Dispatched"  # published to the broker
    PROCESSING = "processing", "Processing"  # a worker is handling it
    PROCESSED = "processed", "Processed"  # handled successfully
    FAILED = "failed", "Failed"  # failed but retryable (backoff scheduled)
    DEAD = "dead", "Dead"  # retries exhausted (dead-letter, needs attention)


class Channel(models.TextChoices):
    """Delivery channels a notification can be sent over."""

    IN_APP = "in_app", "In-App"
    EMAIL = "email", "Email"


class DeliveryStatus(models.TextChoices):
    """Outcome of a single channel delivery attempt."""

    PENDING = "pending", "Pending"
    SENT = "sent", "Sent"
    FAILED = "failed", "Failed"
    SKIPPED = "skipped", "Skipped"  # recipient opted out / no address


class NotificationLevel(models.TextChoices):
    """Severity used for presentation and badge colouring."""

    INFO = "info", "Info"
    WARNING = "warning", "Warning"
    CRITICAL = "critical", "Critical"


# ---------------------------------------------------------------------------
# Transactional outbox
# ---------------------------------------------------------------------------
class OutboxEvent(TenantScopedModel):
    """A domain event committed atomically with the change that produced it.

    Written inside the producing transaction (via
    :func:`apps.notifications.events.emit_event`); published later by the relay
    task. ``dedupe_key`` makes emission idempotent — a second attempt to record
    the same logical event is a no-op rather than a duplicate.
    """

    event_type = models.CharField(
        max_length=64, choices=EventType.choices, db_index=True
    )
    aggregate_type = models.CharField(max_length=64, blank=True, default="")
    aggregate_id = models.UUIDField(null=True, blank=True, db_index=True)
    payload = models.JSONField(
        default=dict,
        blank=True,
        help_text="Serialisable event body consumed by the notification handlers.",
    )
    dedupe_key = models.CharField(
        max_length=128,
        blank=True,
        default="",
        help_text="Idempotency key for emission (empty = never deduplicated).",
    )
    status = models.CharField(
        max_length=16,
        choices=OutboxStatus.choices,
        default=OutboxStatus.PENDING,
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    available_at = models.DateTimeField(
        db_index=True, help_text="Earliest time the relay may dispatch this row."
    )
    occurred_at = models.DateTimeField(
        help_text="When the domain event actually happened."
    )
    processed_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ("created_at",)
        verbose_name = "Outbox event"
        verbose_name_plural = "Outbox events"
        indexes = [
            models.Index(
                fields=["tenant", "status", "available_at"],
                name="outbox_tenant_status_avail_idx",
            ),
            models.Index(
                fields=["tenant", "event_type"], name="outbox_tenant_event_idx"
            ),
        ]
        constraints = [
            UniqueConstraint(
                fields=["tenant", "dedupe_key"],
                condition=Q(deleted_at__isnull=True) & ~Q(dedupe_key=""),
                name="uniq_active_outbox_dedupe_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} [{self.status}]"


# ---------------------------------------------------------------------------
# In-app notifications
# ---------------------------------------------------------------------------
class Notification(TenantScopedModel):
    """An in-app notification shown in a recipient's inbox."""

    recipient = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="notifications",
        help_text="The user this notification is for.",
    )
    event = models.ForeignKey(
        OutboxEvent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
        help_text="The domain event that produced this notification.",
    )
    event_type = models.CharField(
        max_length=64, choices=EventType.choices, db_index=True
    )
    level = models.CharField(
        max_length=16,
        choices=NotificationLevel.choices,
        default=NotificationLevel.INFO,
    )
    title = models.CharField(max_length=255)
    body = models.TextField(blank=True, default="")
    inquiry = models.ForeignKey(
        "inquiries.Inquiry",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
        help_text="Related inquiry, when the event concerns one.",
    )
    data = models.JSONField(
        default=dict, blank=True, help_text="Extra structured context for the UI."
    )
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Notification"
        verbose_name_plural = "Notifications"
        indexes = [
            models.Index(
                fields=["tenant", "recipient", "is_read"],
                name="notif_tenant_recip_read_idx",
            ),
            models.Index(
                fields=["tenant", "recipient", "created_at"],
                name="notif_tenant_recip_created_idx",
            ),
        ]
        constraints = [
            # One in-app notification per (event, recipient) — the idempotency
            # guard that makes re-processing an event harmless.
            UniqueConstraint(
                fields=["tenant", "event", "recipient"],
                condition=Q(deleted_at__isnull=True, event__isnull=False),
                name="uniq_active_notification_per_event_user",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} → {self.recipient_id}"


# ---------------------------------------------------------------------------
# Delivery ledger (history + idempotency)
# ---------------------------------------------------------------------------
class NotificationDelivery(TenantScopedModel):
    """A single delivery of an event to a recipient over one channel.

    Acts as the **notification history** *and* the idempotency gate: the partial
    unique constraint on ``(tenant, event, recipient, channel)`` means a retried
    event can never send the same message twice — the second attempt finds the
    existing row (and, when already ``sent``, skips).
    """

    event = models.ForeignKey(
        OutboxEvent,
        on_delete=models.CASCADE,
        related_name="deliveries",
    )
    recipient = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="notification_deliveries",
    )
    event_type = models.CharField(
        max_length=64, choices=EventType.choices, db_index=True
    )
    channel = models.CharField(max_length=16, choices=Channel.choices, db_index=True)
    status = models.CharField(
        max_length=16,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
        db_index=True,
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Notification delivery"
        verbose_name_plural = "Notification deliveries"
        indexes = [
            models.Index(
                fields=["tenant", "event"], name="deliv_tenant_event_idx"
            ),
            models.Index(
                fields=["tenant", "recipient", "channel"],
                name="deliv_tenant_recip_chan_idx",
            ),
        ]
        constraints = [
            UniqueConstraint(
                fields=["tenant", "event", "recipient", "channel"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_delivery_per_event_user_chan",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.channel}/{self.status} → {self.recipient_id}"


# ---------------------------------------------------------------------------
# Preferences & templates (configuration)
# ---------------------------------------------------------------------------
class NotificationPreference(TenantScopedModel):
    """A user's channel opt-in/out within a tenant.

    An empty ``event_type`` is the **default** for every event; a row with a
    concrete ``event_type`` overrides it for that event. A missing row means the
    channel is enabled.
    """

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="notification_preferences",
    )
    event_type = models.CharField(
        max_length=64,
        choices=EventType.choices,
        blank=True,
        default="",
        help_text="Empty = default preference for all events.",
    )
    in_app_enabled = models.BooleanField(default=True)
    email_enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ("user_id", "event_type")
        verbose_name = "Notification preference"
        verbose_name_plural = "Notification preferences"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "user", "event_type"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_pref_per_user_event",
            ),
        ]

    def __str__(self) -> str:
        scope = self.event_type or "all"
        return f"{self.user_id} [{scope}]"


class NotificationTemplate(TenantScopedModel):
    """A tenant's subject/body override for an event type.

    Templates use :meth:`str.format` with a fixed set of context variables
    (``ticket_number``, ``subject``, ``status``, …). When a template is missing
    or inactive the handler falls back to its built-in wording.
    """

    event_type = models.CharField(
        max_length=64, choices=EventType.choices, db_index=True
    )
    name = models.CharField(max_length=128, blank=True, default="")
    subject_template = models.CharField(max_length=255, blank=True, default="")
    body_template = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("event_type",)
        verbose_name = "Notification template"
        verbose_name_plural = "Notification templates"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "event_type"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_template_per_event",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} template"
