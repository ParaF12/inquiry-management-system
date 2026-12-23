"""Phase 9 — Event-driven notification system tests.

Covers the full reliable-delivery pipeline:

* **Emission** — domain changes write ``OutboxEvent`` rows inside the same
  transaction (Transactional Outbox), idempotent via ``dedupe_key``.
* **Relay** — the Celery Beat publisher claims due rows and dispatches them.
* **Processing** — recipients resolve per event type, preferences are honoured,
  in-app notifications + email deliveries are recorded in the ledger, and
  re-processing is a harmless no-op (idempotency).
* **Failure handling** — retry backoff, dead-lettering, and the API surface
  (inbox, unread count, mark-read, delivery history).
"""

import uuid
from types import SimpleNamespace
from unittest.mock import patch

from django.core import mail
from django.test import override_settings
from django.utils import timezone

from apps.inquiries import services as inquiry_services
from apps.inquiries.models import InquiryStatus
from apps.notifications import services as notif_services
from apps.notifications import tasks as notif_tasks
from apps.notifications.events import emit_event, schedule_retry
from apps.notifications.models import (
    Channel,
    DeliveryStatus,
    EventType,
    Notification,
    NotificationDelivery,
    NotificationPreference,
    OutboxEvent,
    OutboxStatus,
)
from apps.rbac.models import RoleCode
from apps.routing import services as routing_services
from apps.sla.signals import sla_breached, sla_warning
from apps.tenants.context import set_current_tenant
from tests.test_tenants import TenantTestCase

LOC_MEM = "django.core.mail.backends.locmem.EmailBackend"


class NotificationTestCase(TenantTestCase):
    def setUp(self):
        super().setUp()
        self.acme = self.make_tenant("acme")
        self.globex = self.make_tenant("globex")

        self.manager = self.make_user("manager@acme.test", [RoleCode.MANAGER])
        self.add_member(self.acme, self.manager, role_codes=[RoleCode.MANAGER])
        self.agent = self.make_user("agent@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(self.acme, self.agent, role_codes=[RoleCode.SUPPORT_AGENT])
        self.agent2 = self.make_user("agent2@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(self.acme, self.agent2, role_codes=[RoleCode.SUPPORT_AGENT])
        self.customer = self.make_user("cust@acme.test", [RoleCode.CUSTOMER])
        self.add_member(self.acme, self.customer, role_codes=[RoleCode.CUSTOMER])

        # Service-layer calls (post_message etc.) resolve roles via the tenant
        # context — bind acme for the duration of each test.
        set_current_tenant(self.acme)

    def make_inquiry(self, **kwargs):
        kwargs.setdefault("actor", self.customer)
        return inquiry_services.create_inquiry(tenant=self.acme, subject="Help", **kwargs)

    def outbox(self, event_type=None):
        qs = OutboxEvent.all_objects.filter(tenant=self.acme)
        if event_type:
            qs = qs.filter(event_type=event_type)
        return qs


# ---------------------------------------------------------------------------
# Emission (transactional outbox)
# ---------------------------------------------------------------------------
class OutboxEmissionTests(NotificationTestCase):
    def test_inquiry_creation_writes_outbox_event(self):
        inquiry = self.make_inquiry()
        event = self.outbox(EventType.INQUIRY_CREATED).get()
        self.assertEqual(event.status, OutboxStatus.PENDING)
        self.assertEqual(event.aggregate_id, inquiry.pk)
        self.assertEqual(event.payload["ticket_number"], inquiry.ticket_number)

    def test_dedupe_key_makes_emission_idempotent(self):
        emit_event(
            EventType.INQUIRY_CREATED,
            tenant=self.acme,
            dedupe_key="same-key",
            payload={},
        )
        emit_event(
            EventType.INQUIRY_CREATED,
            tenant=self.acme,
            dedupe_key="same-key",
            payload={},
        )
        self.assertEqual(self.outbox().filter(dedupe_key="same-key").count(), 1)

    def test_status_change_and_resolution_emit_events(self):
        inquiry = self.make_inquiry()
        inquiry_services.resolve_inquiry(inquiry, actor=self.agent)
        types = set(self.outbox().values_list("event_type", flat=True))
        self.assertIn(EventType.INQUIRY_STATUS_CHANGED, types)
        self.assertIn(EventType.INQUIRY_RESOLVED, types)

    def test_message_added_emits_event(self):
        inquiry = self.make_inquiry()
        from apps.communications import services as comm_services

        comm_services.post_message(
            inquiry=inquiry, sender=self.customer, content="hello", actor=self.customer
        )
        event = self.outbox(EventType.INQUIRY_MESSAGE_ADDED).get()
        self.assertEqual(event.payload["is_internal"], False)

    def test_assignment_and_reassignment_emit_events(self):
        inquiry = self.make_inquiry()
        routing_services.assign_inquiry(inquiry, agent=self.agent, actor=self.manager)
        routing_services.reassign_inquiry(inquiry, agent=self.agent2, actor=self.manager)
        types = set(self.outbox().values_list("event_type", flat=True))
        self.assertIn(EventType.INQUIRY_ASSIGNED, types)
        self.assertIn(EventType.INQUIRY_REASSIGNED, types)

    def test_sla_signals_emit_events(self):
        inquiry = self.make_inquiry()
        fake = SimpleNamespace(
            tenant=self.acme,
            pk=uuid.uuid4(),
            inquiry_id=inquiry.pk,
            policy=None,
            policy_id=None,
            breached_at=timezone.now(),
        )
        sla_warning.send(sender=object, instance=fake, inquiry=inquiry)
        sla_breached.send(
            sender=object, instance=fake, trigger="resolution_breach", inquiry=inquiry
        )
        types = set(self.outbox().values_list("event_type", flat=True))
        self.assertIn(EventType.SLA_WARNING_TRIGGERED, types)
        self.assertIn(EventType.SLA_BREACHED, types)


# ---------------------------------------------------------------------------
# Relay (publisher half)
# ---------------------------------------------------------------------------
class OutboxRelayTests(NotificationTestCase):
    def test_relay_dispatches_due_events(self):
        self.make_inquiry()
        with patch.object(notif_tasks.process_outbox_event, "delay") as mock_delay:
            result = notif_tasks.relay_outbox_events()
        self.assertGreater(result["dispatched"], 0)
        self.assertTrue(mock_delay.called)
        event = self.outbox(EventType.INQUIRY_CREATED).get()
        self.assertEqual(event.status, OutboxStatus.DISPATCHED)

    def test_relay_skips_future_events(self):
        self.make_inquiry()
        OutboxEvent.all_objects.update(
            available_at=timezone.now() + timezone.timedelta(hours=1)
        )
        result = notif_tasks.relay_outbox_events()
        self.assertEqual(result["dispatched"], 0)


# ---------------------------------------------------------------------------
# Processing (consumer half) — idempotent delivery
# ---------------------------------------------------------------------------
@override_settings(EMAIL_BACKEND=LOC_MEM)
class EventProcessingTests(NotificationTestCase):
    def process_latest(self, event_type):
        event = self.outbox(event_type).latest("created_at")
        return notif_services.process_event(event)

    def test_created_notifies_staff_but_not_creator(self):
        # customer created it → staff get notified
        self.make_inquiry()
        self.process_latest(EventType.INQUIRY_CREATED)
        notified = set(
            Notification.objects.values_list("recipient__email", flat=True)
        )
        self.assertIn(self.agent.email, notified)
        self.assertIn(self.manager.email, notified)
        self.assertNotIn(self.customer.email, notified)

    def test_assignment_notifies_the_agent(self):
        inquiry = self.make_inquiry()
        routing_services.assign_inquiry(inquiry, agent=self.agent, actor=self.manager)
        self.process_latest(EventType.INQUIRY_ASSIGNED)
        notified = set(Notification.objects.values_list("recipient__email", flat=True))
        self.assertIn(self.agent.email, notified)

    def test_reassignment_notifies_both_agents(self):
        inquiry = self.make_inquiry()
        routing_services.assign_inquiry(inquiry, agent=self.agent, actor=self.manager)
        routing_services.reassign_inquiry(inquiry, agent=self.agent2, actor=self.manager)
        self.process_latest(EventType.INQUIRY_REASSIGNED)
        notified = set(Notification.objects.values_list("recipient__email", flat=True))
        self.assertIn(self.agent.email, notified)
        self.assertIn(self.agent2.email, notified)

    def test_status_change_notifies_creator(self):
        inquiry = self.make_inquiry()
        inquiry_services.update_inquiry(
            inquiry, actor=self.agent, status=InquiryStatus.OPEN
        )
        self.process_latest(EventType.INQUIRY_STATUS_CHANGED)
        notified = set(Notification.objects.values_list("recipient__email", flat=True))
        self.assertIn(self.customer.email, notified)

    def test_agent_reply_notifies_customer(self):
        from apps.communications import services as comm_services

        inquiry = self.make_inquiry()
        comm_services.post_message(
            inquiry=inquiry,
            sender=self.agent,
            content="We are on it",
            message_type="agent_reply",
            actor=self.agent,
        )
        self.process_latest(EventType.INQUIRY_MESSAGE_ADDED)
        notified = set(Notification.objects.values_list("recipient__email", flat=True))
        self.assertIn(self.customer.email, notified)

    def test_internal_note_notifies_staff_except_author(self):
        from apps.communications import services as comm_services

        inquiry = self.make_inquiry()
        comm_services.post_message(
            inquiry=inquiry,
            sender=self.agent,
            content="internal",
            is_internal=True,
            actor=self.agent,
        )
        self.process_latest(EventType.INQUIRY_MESSAGE_ADDED)
        notified = set(Notification.objects.values_list("recipient__email", flat=True))
        self.assertIn(self.manager.email, notified)
        self.assertIn(self.agent2.email, notified)
        self.assertNotIn(self.agent.email, notified)
        self.assertNotIn(self.customer.email, notified)

    def test_email_deliveries_are_recorded(self):
        self.make_inquiry()
        self.process_latest(EventType.INQUIRY_CREATED)
        emails = [m for m in mail.outbox if "New inquiry" in m.subject]
        self.assertTrue(len(emails) >= 1)
        deliveries = NotificationDelivery.objects.filter(
            channel=Channel.EMAIL, status=DeliveryStatus.SENT
        )
        self.assertTrue(deliveries.exists())

    def test_processing_is_idempotent(self):
        self.make_inquiry()
        event = self.outbox(EventType.INQUIRY_CREATED).latest("created_at")
        notif_services.process_event(event)
        count_after_first = Notification.objects.count()
        deliveries_after_first = NotificationDelivery.objects.count()
        # Re-process the same event (simulates a retried/duplicated task).
        notif_services.process_event(event)
        self.assertEqual(Notification.objects.count(), count_after_first)
        self.assertEqual(
            NotificationDelivery.objects.count(), deliveries_after_first
        )
        # And the processed event short-circuits.
        result = notif_services.process_event(event)
        self.assertEqual(result["status"], "already_processed")

    def test_email_preference_opt_out(self):
        NotificationPreference.objects.create(
            tenant=self.acme,
            user=self.agent,
            event_type=EventType.INQUIRY_CREATED,
            email_enabled=False,
        )
        self.make_inquiry()
        self.process_latest(EventType.INQUIRY_CREATED)
        agent_email = NotificationDelivery.objects.get(
            recipient=self.agent, channel=Channel.EMAIL
        )
        self.assertEqual(agent_email.status, DeliveryStatus.SKIPPED)
        # in-app still delivered
        self.assertTrue(
            Notification.objects.filter(recipient=self.agent).exists()
        )

    def test_failed_email_is_recorded_not_raised(self):
        with patch("apps.notifications.services.send_mail", side_effect=RuntimeError("smtp down")):
            self.make_inquiry()
            self.process_latest(EventType.INQUIRY_CREATED)
        failed = NotificationDelivery.objects.filter(
            channel=Channel.EMAIL, status=DeliveryStatus.FAILED
        )
        self.assertTrue(failed.exists())
        # Event still completes — one bad channel doesn't sink the event.
        event = self.outbox(EventType.INQUIRY_CREATED).latest("created_at")
        self.assertEqual(event.status, OutboxStatus.PROCESSED)


# ---------------------------------------------------------------------------
# Retry / dead-letter policy
# ---------------------------------------------------------------------------
class RetryPolicyTests(NotificationTestCase):
    def test_schedule_retry_backs_off_then_dead_letters(self):
        self.make_inquiry()
        event = self.outbox().latest("created_at")
        event.status = OutboxStatus.PROCESSING
        event.attempts = event.max_attempts - 1
        schedule_retry(event, error="boom")
        event.refresh_from_db()
        self.assertEqual(event.status, OutboxStatus.PENDING)
        self.assertGreater(event.available_at, timezone.now())

        event.attempts = event.max_attempts
        schedule_retry(event, error="boom again")
        event.refresh_from_db()
        self.assertEqual(event.status, OutboxStatus.DEAD)

    def test_processed_event_is_not_resent_by_task(self):
        self.make_inquiry()
        event = self.outbox().latest("created_at")
        notif_services.process_event(event)
        result = notif_tasks.process_outbox_event.apply(args=[str(event.pk)])
        self.assertEqual(result.result["status"], "already_processed")


# ---------------------------------------------------------------------------
# API surface
# ---------------------------------------------------------------------------
class NotificationApiTests(NotificationTestCase):
    def test_inbox_lists_only_own_notifications(self):
        self.make_inquiry()
        event = self.outbox(EventType.INQUIRY_CREATED).latest("created_at")
        notif_services.process_event(event)

        self.auth(self.agent)
        response = self.client.get("/api/v1/notifications/")
        self.assertEqual(response.status_code, 200)
        emails = {
            n["data"].get("ticket_number") for n in response.json()["results"]
        }
        self.assertTrue(emails)

        self.auth(self.customer)
        response = self.client.get("/api/v1/notifications/")
        # Customer was the creator → not notified about their own inquiry.
        self.assertEqual(len(response.json()["results"]), 0)

    def test_unread_count_and_mark_read(self):
        self.make_inquiry()
        event = self.outbox(EventType.INQUIRY_CREATED).latest("created_at")
        notif_services.process_event(event)

        self.auth(self.agent)
        response = self.client.get("/api/v1/notifications/unread-count/")
        self.assertGreater(response.json()["unread"], 0)

        notification = Notification.objects.filter(recipient=self.agent).first()
        response = self.client.post(f"/api/v1/notifications/{notification.id}/read/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["is_read"])

    def test_cannot_read_another_users_notification(self):
        self.make_inquiry()
        event = self.outbox(EventType.INQUIRY_CREATED).latest("created_at")
        notif_services.process_event(event)
        notification = Notification.objects.filter(recipient=self.agent).first()

        self.auth(self.customer)
        response = self.client.post(f"/api/v1/notifications/{notification.id}/read/")
        self.assertEqual(response.status_code, 403)

    def test_delivery_history_endpoint(self):
        self.make_inquiry()
        event = self.outbox(EventType.INQUIRY_CREATED).latest("created_at")
        notif_services.process_event(event)
        self.auth(self.agent)
        response = self.client.get("/api/v1/notification-deliveries/")
        self.assertEqual(response.status_code, 200)
        self.assertGreater(response.json()["count"], 0)
