"""Notification dispatch: recipients, templates, channels, idempotent delivery.

:func:`process_event` is the single entry point used by the Celery task. It is
**idempotent by construction**: every side effect is guarded by a partial
unique constraint (``uniq_active_notification_per_event_user`` and
``uniq_active_delivery_per_event_user_chan``), so re-processing an event —
a retry, an overlapping worker, a manual replay — can never double-notify.
"""

import logging
from typing import List, Tuple

from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.tenants.models import Membership, MembershipStatus
from apps.tenants.context import set_current_tenant
from apps.tenants.db import set_db_tenant

from .models import (
    Channel,
    DeliveryStatus,
    EventType,
    Notification,
    NotificationDelivery,
    NotificationLevel,
    NotificationPreference,
    NotificationTemplate,
    OutboxEvent,
    OutboxStatus,
)

logger = logging.getLogger(__name__)

STAFF_ROLE_CODES = ("support_agent", "team_leader", "manager", "system_admin")

# Event → (title template, body template). ``{ticket}``, ``{subject}``,
# ``{status}``, ``{actor}``, ``{detail}`` are substituted from the payload.
DEFAULT_TEMPLATES = {
    EventType.INQUIRY_CREATED: (
        "New inquiry {ticket}",
        "{actor} raised \"{subject}\" ({ticket}).",
        NotificationLevel.INFO,
    ),
    EventType.INQUIRY_ASSIGNED: (
        "Inquiry {ticket} assigned to you",
        "\"{subject}\" has been assigned to you.",
        NotificationLevel.INFO,
    ),
    EventType.INQUIRY_REASSIGNED: (
        "Inquiry {ticket} reassigned",
        "\"{subject}\" was reassigned. {detail}",
        NotificationLevel.WARNING,
    ),
    EventType.INQUIRY_STATUS_CHANGED: (
        "Inquiry {ticket}: {status}",
        "\"{subject}\" moved to {status}.",
        NotificationLevel.INFO,
    ),
    EventType.INQUIRY_MESSAGE_ADDED: (
        "New message on {ticket}",
        "New activity on \"{subject}\".",
        NotificationLevel.INFO,
    ),
    EventType.SLA_WARNING_TRIGGERED: (
        "SLA warning on {ticket}",
        "\"{subject}\" is approaching its SLA deadline.",
        NotificationLevel.WARNING,
    ),
    EventType.SLA_BREACHED: (
        "SLA breached on {ticket}",
        "\"{subject}\" has breached its SLA ({detail}).",
        NotificationLevel.CRITICAL,
    ),
    EventType.INQUIRY_RESOLVED: (
        "Inquiry {ticket} resolved",
        "\"{subject}\" has been resolved.",
        NotificationLevel.INFO,
    ),
}


# ---------------------------------------------------------------------------
# Tenant context for worker threads (no request → bind manually)
# ---------------------------------------------------------------------------
def bind_event_tenant(event: OutboxEvent):
    """Bind the event's tenant so scoped managers/queries behave correctly."""
    tenant = event.tenant
    set_current_tenant(tenant)
    set_db_tenant(tenant.pk)
    return tenant


# ---------------------------------------------------------------------------
# Recipients
# ---------------------------------------------------------------------------
def _payload_user(payload: dict, key: str):
    brief = (payload or {}).get(key) or {}
    uid = brief.get("id")
    if not uid:
        return None
    return User.objects.filter(pk=uid).first()


def _staff_users(tenant) -> List[User]:
    """Active tenant members holding any staff role."""
    memberships = (
        Membership.objects.alive()
        .filter(tenant=tenant, status=MembershipStatus.ACTIVE)
        .select_related("user")
        .prefetch_related("roles")
    )
    users = []
    for m in memberships:
        codes = {r.code for r in m.roles.all()}
        if codes & set(STAFF_ROLE_CODES) and m.user.is_active:
            users.append(m.user)
    return users


def resolve_recipients(event: OutboxEvent, inquiry) -> List[User]:
    """Decide who should be notified for ``event``."""
    p = event.payload or {}
    et = event.event_type

    if et == EventType.INQUIRY_CREATED:
        staff = _staff_users(event.tenant)
        creator = _payload_user(p, "actor")
        return [u for u in staff if creator is None or u.pk != creator.pk]

    if et == EventType.INQUIRY_ASSIGNED:
        agent = _payload_user(p, "agent")
        return [agent] if agent else []

    if et == EventType.INQUIRY_REASSIGNED:
        out = []
        for key in ("agent", "previous_agent"):
            u = _payload_user(p, key)
            if u:
                out.append(u)
        return out

    if et == EventType.INQUIRY_MESSAGE_ADDED:
        sender = _payload_user(p, "sender")
        is_internal = bool(p.get("is_internal"))
        msg_type = p.get("message_type", "")
        if is_internal or msg_type == "internal":
            # Internal notes notify staff (except the author).
            return [u for u in _staff_users(event.tenant) if sender is None or u.pk != sender.pk]
        if msg_type == "agent_reply":
            # Customer-facing reply → notify the inquiry creator.
            creator = getattr(inquiry, "created_by", None) if inquiry else None
            return [creator] if creator else []
        # Customer message → assigned agent, else all staff.
        agent = getattr(inquiry, "assigned_agent", None) if inquiry else None
        if agent:
            return [agent]
        return [u for u in _staff_users(event.tenant) if sender is None or u.pk != sender.pk]

    if et in (EventType.INQUIRY_STATUS_CHANGED, EventType.INQUIRY_RESOLVED):
        creator = getattr(inquiry, "created_by", None) if inquiry else None
        return [creator] if creator else []

    if et in (EventType.SLA_WARNING_TRIGGERED, EventType.SLA_BREACHED):
        agent = getattr(inquiry, "assigned_agent", None) if inquiry else None
        if agent:
            return [agent]
        return _staff_users(event.tenant)

    return []


# ---------------------------------------------------------------------------
# Preferences & templates
# ---------------------------------------------------------------------------
def preference_enabled(user, tenant, event_type: str, channel: Channel) -> bool:
    """Check opt-in: specific event row wins, then the '' default row, else True."""
    specific = (
        NotificationPreference.objects.alive()
        .filter(tenant=tenant, user=user, event_type=event_type)
        .first()
    )
    default = (
        NotificationPreference.objects.alive()
        .filter(tenant=tenant, user=user, event_type="")
        .first()
    )
    pref = specific or default
    if pref is None:
        return True
    return pref.in_app_enabled if channel == Channel.IN_APP else pref.email_enabled


def render_template(event: OutboxEvent) -> Tuple[str, str, str]:
    """Return (title, body, level) honouring tenant template overrides."""
    p = event.payload or {}
    ctx = {
        "ticket": p.get("ticket_number", ""),
        "subject": p.get("subject", ""),
        "status": (p.get("to_status") or p.get("status") or "").replace("_", " "),
        "actor": (p.get("actor") or {}).get("full_name", "Someone"),
        "detail": p.get("trigger") or p.get("strategy") or "",
        "agent": (p.get("agent") or {}).get("full_name", ""),
    }

    tpl = (
        NotificationTemplate.objects.alive()
        .filter(tenant=event.tenant, event_type=event.event_type, is_active=True)
        .first()
    )
    default = DEFAULT_TEMPLATES.get(event.event_type, ("Notification", "{subject}", NotificationLevel.INFO))

    def _safe(fmt: str) -> str:
        try:
            return fmt.format(**ctx)
        except Exception:
            return fmt

    title_tpl = (tpl.subject_template if tpl and tpl.subject_template else "") or default[0]
    body_tpl = (tpl.body_template if tpl and tpl.body_template else "") or default[1]
    level = default[2]
    return _safe(title_tpl), _safe(body_tpl), level


# ---------------------------------------------------------------------------
# Processing
# ---------------------------------------------------------------------------
def get_inquiry_for(event: OutboxEvent):
    from apps.inquiries.models import Inquiry

    inquiry_id = (event.payload or {}).get("inquiry_id")
    if not inquiry_id:
        return None
    return Inquiry.all_objects.alive().filter(pk=inquiry_id).first()


def process_event(event: OutboxEvent) -> dict:
    """Deliver one outbox event across its recipients and channels.

    Idempotent: guarded by the unique constraints on Notification and
    NotificationDelivery. Safe to call repeatedly.
    """
    bind_event_tenant(event)
    if event.status == OutboxStatus.PROCESSED:
        return {"status": "already_processed"}

    event.status = OutboxStatus.PROCESSING
    event.save(update_fields=["status", "updated_at"])

    inquiry = get_inquiry_for(event)
    recipients = resolve_recipients(event, inquiry)
    title, body, level = render_template(event)

    stats = {"recipients": len(recipients), "sent": 0, "skipped": 0, "failed": 0}

    for user in recipients:
        for channel in (Channel.IN_APP, Channel.EMAIL):
            stats_key = _deliver(
                event=event,
                user=user,
                channel=channel,
                title=title,
                body=body,
                level=level,
                inquiry=inquiry,
            )
            stats[stats_key] += 1

    event.status = OutboxStatus.PROCESSED
    event.processed_at = timezone.now()
    event.last_error = ""
    event.save(update_fields=["status", "processed_at", "last_error", "updated_at"])
    return stats


def _deliver(*, event, user, channel, title, body, level, inquiry) -> str:
    """Create/complete one (event, recipient, channel) delivery. Returns stat key."""
    if not preference_enabled(user, event.tenant, event.event_type, channel):
        _record_delivery(event, user, channel, DeliveryStatus.SKIPPED, error="opted out")
        return "skipped"

    if channel == Channel.EMAIL and not user.email:
        _record_delivery(event, user, channel, DeliveryStatus.SKIPPED, error="no email")
        return "skipped"

    delivery = _get_or_create_delivery(event, user, channel)
    if delivery is None:
        return "skipped"  # raced duplicate — another worker owns it
    if delivery.status == DeliveryStatus.SENT:
        return "sent"  # already delivered — idempotent no-op

    delivery.attempts += 1
    try:
        if channel == Channel.IN_APP:
            _get_or_create_notification(event, user, title, body, level, inquiry)
        else:
            send_mail(
                subject=title,
                message=body,
                from_email=None,
                recipient_list=[user.email],
                fail_silently=False,
            )
        delivery.status = DeliveryStatus.SENT
        delivery.sent_at = timezone.now()
        delivery.error = ""
    except Exception as exc:  # noqa: BLE001 - record and continue other deliveries
        logger.exception("Delivery failed: event=%s user=%s channel=%s", event.pk, user.pk, channel)
        delivery.status = DeliveryStatus.FAILED
        delivery.error = str(exc)[:4000]
    delivery.save()
    return "sent" if delivery.status == DeliveryStatus.SENT else "failed"


def _get_or_create_delivery(event, user, channel):
    try:
        with transaction.atomic():
            return NotificationDelivery.all_objects.get_or_create(
                tenant=event.tenant,
                event=event,
                recipient=user,
                channel=channel,
                defaults={
                    "event_type": event.event_type,
                    "status": DeliveryStatus.PENDING,
                },
            )[0]
    except IntegrityError:
        # Lost a race with a concurrent worker — treat as handled.
        return None


def _record_delivery(event, user, channel, status, *, error=""):
    try:
        with transaction.atomic():
            NotificationDelivery.all_objects.get_or_create(
                tenant=event.tenant,
                event=event,
                recipient=user,
                channel=channel,
                defaults={
                    "event_type": event.event_type,
                    "status": status,
                    "error": error,
                    "sent_at": timezone.now() if status == DeliveryStatus.SKIPPED else None,
                },
            )
    except IntegrityError:
        pass


def _get_or_create_notification(event, user, title, body, level, inquiry):
    try:
        with transaction.atomic():
            Notification.all_objects.get_or_create(
                tenant=event.tenant,
                event=event,
                recipient=user,
                defaults={
                    "event_type": event.event_type,
                    "level": level,
                    "title": title,
                    "body": body,
                    "inquiry": inquiry,
                    "data": event.payload or {},
                },
            )
    except IntegrityError:
        pass


def mark_read(notification: Notification, user) -> None:
    if notification.recipient_id != user.pk:
        raise PermissionError("Cannot mark another user's notification.")
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at", "updated_at"])
