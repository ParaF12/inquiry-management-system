"""Phase 8 — SLA management & escalation engine tests.

Layers exercised:

* **Unit** — the pure business-hours arithmetic (windows, day/weekend/holiday
  roll-overs, "minutes between") and the service layer's deadline computation,
  pause/resume, first-response/resolution settlement, warning + breach
  detection and escalation (including the idempotency / duplicate guards).
* **Integration** — the ``post_save`` wiring (an inquiry starts a clock, an
  agent reply stops the first-response clock, resolution settles it, a pause
  status pauses it), the Celery sweep, the tenant-scoped API (configuration
  CRUD, instance actions, reporting, RBAC) and cross-tenant isolation.
"""

import importlib

try:  # Python 3.9+
    from zoneinfo import ZoneInfo
except ImportError:  # Python 3.8 (backports.zoneinfo is installed)
    from backports.zoneinfo import ZoneInfo

from datetime import date, datetime, time as dtime, timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.communications import services as communications_services
from apps.communications.models import MessageType
from apps.inquiries import services as inquiry_services
from apps.inquiries.models import InquiryStatus
from apps.rbac.models import RoleCode
from apps.sla import selectors, services
from apps.sla import tasks as sla_tasks
from apps.sla.business_hours import (
    add_business_minutes,
    business_minutes_between,
    normalize_holidays,
    normalize_windows,
    resolve_timezone,
)
from apps.sla.models import (
    BusinessHours,
    EscalationAction,
    EscalationEvent,
    EscalationRule,
    EscalationTrigger,
    SLAInstance,
    SLAInstanceStatus,
    SLAPolicy,
)
from apps.tenants.context import clear_current_tenant, set_current_tenant
from tests.test_tenants import TenantTestCase

UTC = ZoneInfo("UTC")

BUSINESS_HOURS_URL = "/api/v1/sla/business-hours/"
HOLIDAYS_URL = "/api/v1/sla/holiday-calendars/"
POLICIES_URL = "/api/v1/sla/policies/"
ESCALATION_URL = "/api/v1/sla/escalation-rules/"
INSTANCES_URL = "/api/v1/sla/instances/"
REPORT_URL = "/api/v1/sla/report/"

WEEKDAY_WINDOW = [
    {"weekday": day, "start": "09:00", "end": "17:00"} for day in range(5)
]


# ---------------------------------------------------------------------------
# Pure business-hours arithmetic (no database)
# ---------------------------------------------------------------------------
class BusinessHoursArithmeticTests(TestCase):
    def test_no_windows_means_a_24x7_clock(self):
        start = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)  # Monday
        self.assertEqual(
            add_business_minutes(start, 90), start + timedelta(minutes=90)
        )
        self.assertEqual(business_minutes_between(start, start + timedelta(hours=2)), 120)

    def test_add_minutes_inside_a_single_window(self):
        windows = normalize_windows(WEEKDAY_WINDOW)
        start = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
        self.assertEqual(
            add_business_minutes(start, 60, windows=windows, tz=UTC),
            datetime(2026, 1, 5, 10, 0, tzinfo=UTC),
        )

    def test_add_minutes_rolls_over_to_the_next_working_day(self):
        windows = normalize_windows(WEEKDAY_WINDOW)
        start = datetime(2026, 1, 5, 16, 30, tzinfo=UTC)  # Monday
        # 30 min Mon + 30 min Tue -> Tue 09:30.
        self.assertEqual(
            add_business_minutes(start, 60, windows=windows, tz=UTC),
            datetime(2026, 1, 6, 9, 30, tzinfo=UTC),
        )

    def test_add_minutes_skips_the_weekend(self):
        windows = normalize_windows(WEEKDAY_WINDOW)
        start = datetime(2026, 1, 2, 16, 30, tzinfo=UTC)  # Friday
        self.assertEqual(
            add_business_minutes(start, 60, windows=windows, tz=UTC),
            datetime(2026, 1, 5, 9, 30, tzinfo=UTC),  # Monday
        )

    def test_add_minutes_skips_holidays(self):
        windows = normalize_windows(WEEKDAY_WINDOW)
        holidays = {date(2026, 1, 5)}  # Monday is a holiday
        start = datetime(2026, 1, 2, 16, 30, tzinfo=UTC)  # Friday
        self.assertEqual(
            add_business_minutes(
                start, 60, windows=windows, holidays=holidays, tz=UTC
            ),
            datetime(2026, 1, 6, 9, 30, tzinfo=UTC),  # Tuesday
        )

    def test_between_within_a_window(self):
        windows = normalize_windows(WEEKDAY_WINDOW)
        self.assertEqual(
            business_minutes_between(
                datetime(2026, 1, 5, 9, 0, tzinfo=UTC),
                datetime(2026, 1, 5, 10, 30, tzinfo=UTC),
                windows=windows,
                tz=UTC,
            ),
            90,
        )

    def test_between_a_closed_weekend_is_zero(self):
        windows = normalize_windows(WEEKDAY_WINDOW)
        self.assertEqual(
            business_minutes_between(
                datetime(2026, 1, 2, 17, 0, tzinfo=UTC),  # Friday close
                datetime(2026, 1, 5, 9, 0, tzinfo=UTC),  # Monday open
                windows=windows,
                tz=UTC,
            ),
            0,
        )

    def test_between_across_a_weekend_counts_only_working_minutes(self):
        windows = normalize_windows(WEEKDAY_WINDOW)
        self.assertEqual(
            business_minutes_between(
                datetime(2026, 1, 2, 16, 0, tzinfo=UTC),  # Friday
                datetime(2026, 1, 5, 10, 0, tzinfo=UTC),  # Monday
                windows=windows,
                tz=UTC,
            ),
            120,  # 60 min Fri + 60 min Mon
        )

    def test_normalize_windows_drops_malformed_entries(self):
        windows = normalize_windows(
            [
                {"weekday": "x", "start": "09:00", "end": "17:00"},
                {"weekday": 0, "start": "09:00", "end": "17:00"},  # valid
                {"weekday": 7, "start": "09:00", "end": "17:00"},  # out of range
                {"weekday": 1, "start": "17:00", "end": "09:00"},  # end <= start
                "not-a-dict",
            ]
        )
        self.assertEqual(windows, {0: [(dtime(9, 0), dtime(17, 0))]})

    def test_normalize_holidays_accepts_strings_and_objects(self):
        holidays = normalize_holidays(
            ["2026-01-01", {"date": "2026-12-25", "name": "Xmas"}, None, "bad"]
        )
        self.assertEqual(holidays, {date(2026, 1, 1), date(2026, 12, 25)})

    def test_resolve_timezone_falls_back_to_utc(self):
        self.assertEqual(resolve_timezone("Not/AZone"), ZoneInfo("UTC"))
        self.assertEqual(resolve_timezone(None), ZoneInfo("UTC"))


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------
class SLATestCase(TenantTestCase):
    """Two tenants, staff + customer users and a priority."""

    def setUp(self):
        super().setUp()
        self.acme = self.make_tenant("acme")
        self.globex = self.make_tenant("globex")

        self.manager = self.make_user("manager@acme.test", [RoleCode.MANAGER])
        self.add_member(self.acme, self.manager, role_codes=[RoleCode.MANAGER])

        self.agent = self.make_user("agent@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(self.acme, self.agent, role_codes=[RoleCode.SUPPORT_AGENT])

        self.customer_user = self.make_user("cust@acme.test", [RoleCode.CUSTOMER])
        self.add_member(
            self.acme, self.customer_user, role_codes=[RoleCode.CUSTOMER]
        )

        self.priority_high = inquiry_services.create_priority(
            tenant=self.acme, name="High", code="high", level=3
        )

    # -- helpers ---------------------------------------------------------
    def make_inquiry(self, **kwargs):
        kwargs.setdefault("tenant", self.acme)
        kwargs.setdefault("subject", "Subject")
        return inquiry_services.create_inquiry(**kwargs)

    def make_business_hours(self, **kwargs):
        kwargs.setdefault("tenant", self.acme)
        kwargs.setdefault("name", "Standard")
        kwargs.setdefault("timezone", "UTC")
        kwargs.setdefault("schedule", WEEKDAY_WINDOW)
        return BusinessHours.all_objects.create(**kwargs)

    def make_policy(self, **kwargs):
        kwargs.setdefault("tenant", self.acme)
        kwargs.setdefault("name", "Default Policy")
        return SLAPolicy.all_objects.create(**kwargs)


# ---------------------------------------------------------------------------
# Lifecycle: start / resolve policy / snapshot
# ---------------------------------------------------------------------------
class SLALifecycleTests(SLATestCase):
    def test_start_sla_creates_instance_with_absolute_deadlines(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy(first_response_minutes=60, resolution_minutes=480)
        start = timezone.now()
        instance = services.start_sla(inquiry, policy=policy, start=start)
        self.assertEqual(instance.status, SLAInstanceStatus.ACTIVE)
        self.assertEqual(instance.started_at, start)
        self.assertEqual(
            instance.first_response_due_at, start + timedelta(minutes=60)
        )
        self.assertEqual(
            instance.resolution_due_at, start + timedelta(minutes=480)
        )

    def test_start_sla_is_idempotent(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy()
        first = services.start_sla(inquiry, policy=policy)
        second = services.start_sla(inquiry, policy=policy)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(
            SLAInstance.all_objects.filter(inquiry=inquiry).count(), 1
        )

    def test_start_sla_without_a_policy_is_a_noop(self):
        inquiry = self.make_inquiry()
        self.assertIsNone(services.start_sla(inquiry))

    def test_only_one_live_instance_per_inquiry_is_allowed(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy()
        services.start_sla(inquiry, policy=policy)
        now = timezone.now()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                SLAInstance.all_objects.create(
                    tenant=self.acme,
                    inquiry=inquiry,
                    policy=policy,
                    started_at=now,
                    first_response_due_at=now,
                    resolution_due_at=now,
                )

    def test_priority_policy_wins_over_the_tenant_default(self):
        self.make_policy(name="Default", is_default=True)
        priority_policy = self.make_policy(name="High", priority=self.priority_high)
        inquiry = self.make_inquiry(priority=self.priority_high)
        self.assertEqual(
            services.resolve_policy(self.acme, inquiry).pk, priority_policy.pk
        )

    def test_policy_snapshot_freezes_the_deadline_inputs(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy(first_response_minutes=60)
        start = timezone.now()
        instance = services.start_sla(inquiry, policy=policy, start=start)
        # Edit the policy afterwards: the live clock must not move.
        policy.first_response_minutes = 999
        policy.save(update_fields=["first_response_minutes", "updated_at"])
        instance.refresh_from_db()
        self.assertEqual(instance.policy_snapshot["first_response_minutes"], 60)
        self.assertEqual(
            instance.first_response_due_at, start + timedelta(minutes=60)
        )


# ---------------------------------------------------------------------------
# Pause conditions
# ---------------------------------------------------------------------------
class SLAPauseTests(SLATestCase):
    def test_pause_and_resume_pushes_deadlines_by_the_paused_time(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy(first_response_minutes=120, resolution_minutes=240)
        start = timezone.now()
        instance = services.start_sla(inquiry, policy=policy, start=start)
        original_first_due = instance.first_response_due_at

        paused = services.pause_sla(instance)
        self.assertEqual(paused.status, SLAInstanceStatus.PAUSED)
        self.assertIsNotNone(paused.paused_at)

        # Pretend 30 minutes elapsed while paused, then resume.
        SLAInstance.all_objects.filter(pk=instance.pk).update(
            paused_at=timezone.now() - timedelta(minutes=30)
        )
        instance.refresh_from_db()
        resumed = services.resume_sla(instance)

        self.assertEqual(resumed.status, SLAInstanceStatus.ACTIVE)
        self.assertIsNone(resumed.paused_at)
        self.assertEqual(
            resumed.first_response_due_at,
            original_first_due + timedelta(minutes=30),
        )
        self.assertGreaterEqual(resumed.total_paused_seconds, 30 * 60)

    def test_pausing_an_already_paused_clock_is_a_noop(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy()
        instance = services.start_sla(inquiry, policy=policy)
        services.pause_sla(instance)
        paused_at = SLAInstance.all_objects.get(pk=instance.pk).paused_at
        again = services.pause_sla(SLAInstance.all_objects.get(pk=instance.pk))
        self.assertEqual(again.status, SLAInstanceStatus.PAUSED)
        # The original pause timestamp is preserved.
        self.assertEqual(
            SLAInstance.all_objects.get(pk=instance.pk).paused_at, paused_at
        )


# ---------------------------------------------------------------------------
# First response & resolution settlement
# ---------------------------------------------------------------------------
class SLAOutcomeTests(SLATestCase):
    def _clock(self, **policy_kwargs):
        inquiry = self.make_inquiry()
        policy = self.make_policy(**policy_kwargs)
        start = timezone.now()
        return inquiry, services.start_sla(inquiry, policy=policy, start=start), start

    def test_first_response_on_time_does_not_breach(self):
        inquiry, instance, start = self._clock(
            first_response_minutes=60, resolution_minutes=480
        )
        services.record_first_response(inquiry, at=start + timedelta(minutes=30))
        instance.refresh_from_db()
        self.assertIsNotNone(instance.first_responded_at)
        self.assertFalse(instance.first_response_breached)
        self.assertTrue(instance.first_response_met)

    def test_first_response_late_breaches(self):
        inquiry, instance, start = self._clock(
            first_response_minutes=60, resolution_minutes=480
        )
        services.record_first_response(inquiry, at=start + timedelta(minutes=90))
        instance.refresh_from_db()
        self.assertTrue(instance.first_response_breached)
        self.assertIsNotNone(instance.breached_at)

    def test_resolution_on_time_marks_the_instance_met(self):
        inquiry, instance, start = self._clock(
            first_response_minutes=60, resolution_minutes=480
        )
        services.record_first_response(inquiry, at=start + timedelta(minutes=30))
        services.mark_resolved(inquiry, at=start + timedelta(minutes=120))
        instance.refresh_from_db()
        self.assertEqual(instance.status, SLAInstanceStatus.MET)
        self.assertFalse(instance.resolution_breached)

    def test_resolution_late_marks_the_instance_breached(self):
        inquiry, instance, start = self._clock(
            first_response_minutes=60, resolution_minutes=480
        )
        services.mark_resolved(inquiry, at=start + timedelta(minutes=600))
        instance.refresh_from_db()
        self.assertEqual(instance.status, SLAInstanceStatus.BREACHED)
        self.assertTrue(instance.resolution_breached)


# ---------------------------------------------------------------------------
# Evaluation: warning + breach detection (idempotent)
# ---------------------------------------------------------------------------
class SLAEvaluationTests(SLATestCase):
    def _clock(self, **policy_kwargs):
        inquiry = self.make_inquiry()
        policy = self.make_policy(**policy_kwargs)
        start = timezone.now()
        return inquiry, services.start_sla(inquiry, policy=policy, start=start), start

    def test_warning_fires_inside_the_threshold_window(self):
        _, instance, start = self._clock(
            first_response_minutes=100,
            resolution_minutes=1000,
            warning_threshold_percent=80,
        )
        result = services.evaluate_instance(instance, now=start + timedelta(minutes=85))
        self.assertTrue(result["warning"])
        instance.refresh_from_db()
        self.assertIsNotNone(instance.warning_sent_at)

    def test_warning_is_not_emitted_twice(self):
        _, instance, start = self._clock(
            first_response_minutes=100,
            resolution_minutes=1000,
            warning_threshold_percent=80,
        )
        first = services.evaluate_instance(instance, now=start + timedelta(minutes=85))
        second = services.evaluate_instance(instance, now=start + timedelta(minutes=86))
        self.assertTrue(first["warning"])
        self.assertFalse(second["warning"])

    def test_first_response_breach_is_detected(self):
        _, instance, start = self._clock(
            first_response_minutes=100, resolution_minutes=1000
        )
        result = services.evaluate_instance(
            instance, now=start + timedelta(minutes=101)
        )
        self.assertTrue(result["first_response_breach"])
        instance.refresh_from_db()
        self.assertEqual(instance.status, SLAInstanceStatus.BREACHED)

    def test_evaluation_of_a_final_instance_is_skipped(self):
        _, instance, start = self._clock(
            first_response_minutes=100, resolution_minutes=1000
        )
        services.evaluate_instance(instance, now=start + timedelta(minutes=101))
        again = services.evaluate_instance(instance, now=start + timedelta(minutes=102))
        self.assertTrue(again["skipped"])


# ---------------------------------------------------------------------------
# Escalation (idempotency / duplicate guards)
# ---------------------------------------------------------------------------
class SLAEscalationTests(SLATestCase):
    def _clock_with_rule(self, **rule_kwargs):
        inquiry = self.make_inquiry()
        policy = self.make_policy(first_response_minutes=10, resolution_minutes=100)
        rule_kwargs.setdefault("tenant", self.acme)
        rule_kwargs.setdefault("policy", policy)
        rule_kwargs.setdefault("trigger", EscalationTrigger.FIRST_RESPONSE_BREACH)
        rule_kwargs.setdefault("order", 1)
        rule_kwargs.setdefault("action", EscalationAction.NOTIFY)
        rule = EscalationRule.all_objects.create(**rule_kwargs)
        start = timezone.now()
        instance = services.start_sla(inquiry, policy=policy, start=start)
        return inquiry, instance, rule, start

    def test_a_breach_fires_the_rule_once(self):
        inquiry, instance, rule, start = self._clock_with_rule()
        services.evaluate_instance(instance, now=start + timedelta(minutes=11))
        events = EscalationEvent.all_objects.filter(instance=instance)
        self.assertEqual(events.count(), 1)
        self.assertEqual(events.first().rule_id, rule.pk)
        self.assertEqual(
            events.first().trigger, EscalationTrigger.FIRST_RESPONSE_BREACH
        )

    def test_escalation_is_deduplicated(self):
        _, instance, _, _ = self._clock_with_rule()
        first = services.escalate(
            instance, trigger=EscalationTrigger.FIRST_RESPONSE_BREACH
        )
        second = services.escalate(
            instance, trigger=EscalationTrigger.FIRST_RESPONSE_BREACH
        )
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 0)
        self.assertEqual(
            EscalationEvent.all_objects.filter(instance=instance).count(), 1
        )

    def test_escalate_status_action_moves_the_inquiry(self):
        inquiry, instance, _, _ = self._clock_with_rule(
            action=EscalationAction.ESCALATE_STATUS
        )
        services.escalate(
            instance, trigger=EscalationTrigger.FIRST_RESPONSE_BREACH
        )
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.status, InquiryStatus.ESCALATED)

    def test_reassign_action_assigns_the_target_agent(self):
        inquiry, instance, _, _ = self._clock_with_rule(
            action=EscalationAction.REASSIGN, escalate_to=self.agent
        )
        services.escalate(
            instance, trigger=EscalationTrigger.FIRST_RESPONSE_BREACH
        )
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.assigned_agent, self.agent)

    def test_final_statuses_are_not_evaluated_by_the_warning_path(self):
        _, instance, _, start = self._clock_with_rule()
        services.cancel_sla(instance.inquiry)
        instance.refresh_from_db()
        result = services.evaluate_instance(instance, now=start + timedelta(minutes=11))
        self.assertTrue(result["skipped"])


# ---------------------------------------------------------------------------
# Inbound signal wiring
# ---------------------------------------------------------------------------
class SLAWiringTests(SLATestCase):
    def test_creating_an_inquiry_starts_a_clock(self):
        self.make_policy(first_response_minutes=60, resolution_minutes=480)
        inquiry = self.make_inquiry()
        self.assertIsNotNone(selectors.get_active_instance(inquiry))

    def test_agent_reply_stops_the_first_response_clock(self):
        self.make_policy()
        inquiry = self.make_inquiry()
        # An agent reply is only accepted while a tenant is bound (the request
        # would normally provide it); bind it explicitly for the unit test.
        token = set_current_tenant(self.acme)
        try:
            communications_services.post_message(
                inquiry=inquiry,
                sender=self.agent,
                content="On it.",
                message_type=MessageType.AGENT_REPLY,
            )
        finally:
            clear_current_tenant(token)
        instance = selectors.get_active_instance(inquiry)
        instance.refresh_from_db()
        self.assertIsNotNone(instance.first_responded_at)

    def test_resolving_an_inquiry_settles_the_clock(self):
        self.make_policy(first_response_minutes=60, resolution_minutes=480)
        inquiry = self.make_inquiry()
        inquiry_services.resolve_inquiry(inquiry, actor=self.agent)
        instance = selectors.get_active_instance(inquiry)
        instance.refresh_from_db()
        self.assertEqual(instance.status, SLAInstanceStatus.MET)

    def test_a_pause_status_pauses_the_clock(self):
        self.make_policy(pause_statuses=[InquiryStatus.PENDING])
        inquiry = self.make_inquiry()
        inquiry_services.update_inquiry(
            inquiry, status=InquiryStatus.PENDING, actor=self.agent
        )
        instance = selectors.get_active_instance(inquiry)
        instance.refresh_from_db()
        self.assertEqual(instance.status, SLAInstanceStatus.PAUSED)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
class SLAReportingTests(SLATestCase):
    def test_report_aggregates_the_tenant(self):
        policy = self.make_policy(first_response_minutes=60, resolution_minutes=480)
        met = self.make_inquiry()
        breached = self.make_inquiry()
        services.start_sla(met, policy=policy)
        start = timezone.now()
        services.start_sla(breached, policy=policy, start=start)
        # One met, one breached.
        services.mark_resolved(met, at=timezone.now())
        services.mark_resolved(breached, at=start + timedelta(minutes=600))

        report = selectors.sla_report(tenant=self.acme)
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["met"], 1)
        self.assertEqual(report["breached"], 1)
        self.assertEqual(report["met_rate"], 50)
        self.assertEqual(report["breach_rate"], 50)


# ---------------------------------------------------------------------------
# Celery tasks (idempotent background processing)
# ---------------------------------------------------------------------------
class SLATaskTests(SLATestCase):
    def test_sweep_detects_breaches_and_is_idempotent(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy(first_response_minutes=60, resolution_minutes=480)
        start = timezone.now()
        instance = services.start_sla(inquiry, policy=policy, start=start)
        # Force both deadlines into the past.
        SLAInstance.all_objects.filter(pk=instance.pk).update(
            first_response_due_at=timezone.now() - timedelta(minutes=1),
            resolution_due_at=timezone.now() - timedelta(minutes=1),
        )

        summary = sla_tasks.sweep_sla_deadlines()
        self.assertEqual(summary["breached"], 1)

        # A second sweep finds nothing new to breach.
        again = sla_tasks.sweep_sla_deadlines()
        self.assertEqual(again["breached"], 0)

    def test_evaluate_single_instance_task(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy(first_response_minutes=60, resolution_minutes=480)
        start = timezone.now()
        instance = services.start_sla(inquiry, policy=policy, start=start)
        SLAInstance.all_objects.filter(pk=instance.pk).update(
            first_response_due_at=timezone.now() - timedelta(minutes=1)
        )
        result = sla_tasks.evaluate_sla_instance(str(instance.pk))
        self.assertTrue(result["first_response_breach"])

    def test_evaluate_task_for_a_missing_instance_is_safe(self):
        result = sla_tasks.evaluate_sla_instance("00000000-0000-0000-0000-000000000000")
        self.assertTrue(result["skipped"])


# ---------------------------------------------------------------------------
# Configuration API
# ---------------------------------------------------------------------------
class SLAConfigurationApiTests(SLATestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.manager)

    def test_manager_can_create_business_hours(self):
        response = self.client.post(
            BUSINESS_HOURS_URL,
            {"name": "24x7", "timezone": "UTC", "schedule": []},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_malformed_schedule_is_rejected(self):
        response = self.client.post(
            BUSINESS_HOURS_URL,
            {
                "name": "Bad",
                "schedule": [{"weekday": 9, "start": "09:00", "end": "17:00"}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_manager_can_create_a_policy(self):
        response = self.client.post(
            POLICIES_URL,
            {
                "name": "Standard",
                "first_response_minutes": 30,
                "resolution_minutes": 120,
                "is_default": True,
                "pause_statuses": [InquiryStatus.PENDING],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["first_response_minutes"], 30)

    def test_a_second_default_policy_is_rejected(self):
        self.make_policy(name="First", is_default=True)
        response = self.client.post(
            POLICIES_URL,
            {"name": "Second", "is_default": True},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_policy_cannot_reference_a_foreign_priority(self):
        foreign = inquiry_services.create_priority(
            tenant=self.globex, name="G", code="g", level=1
        )
        response = self.client.post(
            POLICIES_URL,
            {"name": "Bad", "priority": str(foreign.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_reassign_rule_requires_a_target_agent(self):
        policy = self.make_policy()
        response = self.client.post(
            ESCALATION_URL,
            {
                "policy": str(policy.id),
                "trigger": EscalationTrigger.WARNING,
                "order": 1,
                "action": EscalationAction.REASSIGN,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_manager_can_create_a_valid_escalation_rule(self):
        policy = self.make_policy()
        response = self.client.post(
            ESCALATION_URL,
            {
                "policy": str(policy.id),
                "trigger": EscalationTrigger.RESOLUTION_BREACH,
                "order": 1,
                "action": EscalationAction.ESCALATE_STATUS,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_customer_cannot_write_configuration(self):
        self.auth(self.customer_user)
        response = self.client.post(
            HOLIDAYS_URL, {"name": "Holidays", "holidays": []}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_member_without_membership_is_forbidden(self):
        stranger = self.make_user("stranger@example.com", [RoleCode.MANAGER])
        self.auth(stranger)
        self.assertEqual(self.client.get(POLICIES_URL).status_code, 403)


# ---------------------------------------------------------------------------
# Instance & report API
# ---------------------------------------------------------------------------
class SLAInstanceApiTests(SLATestCase):
    def test_customer_only_sees_their_own_instances(self):
        policy = self.make_policy()
        own = self.make_inquiry(actor=self.customer_user)
        other = self.make_inquiry()
        services.start_sla(own, policy=policy)
        services.start_sla(other, policy=policy)

        self.auth(self.customer_user)
        response = self.client.get(INSTANCES_URL)
        self.assertEqual(response.status_code, 200)
        ticket_numbers = [
            row["inquiry"]["ticket_number"] for row in response.json()["results"]
        ]
        self.assertEqual(ticket_numbers, [own.ticket_number])

    def test_staff_can_pause_and_resume_an_instance(self):
        inquiry = self.make_inquiry()
        policy = self.make_policy()
        instance = services.start_sla(inquiry, policy=policy)

        self.auth(self.agent)
        paused = self.client.post(f"{INSTANCES_URL}{instance.id}/pause/")
        self.assertEqual(paused.status_code, 200, paused.content)
        self.assertEqual(paused.json()["status"], SLAInstanceStatus.PAUSED)

        resumed = self.client.post(f"{INSTANCES_URL}{instance.id}/resume/")
        self.assertEqual(resumed.status_code, 200, resumed.content)
        self.assertEqual(resumed.json()["status"], SLAInstanceStatus.ACTIVE)

    def test_customer_cannot_pause_an_instance(self):
        inquiry = self.make_inquiry(actor=self.customer_user)
        policy = self.make_policy()
        instance = services.start_sla(inquiry, policy=policy)

        self.auth(self.customer_user)
        response = self.client.post(f"{INSTANCES_URL}{instance.id}/pause/")
        self.assertEqual(response.status_code, 403)

    def test_report_requires_staff(self):
        self.auth(self.customer_user)
        self.assertEqual(self.client.get(REPORT_URL).status_code, 403)

    def test_staff_can_read_the_report(self):
        self.auth(self.agent)
        response = self.client.get(REPORT_URL)
        self.assertEqual(response.status_code, 200)
        self.assertIn("total", response.json())


# ---------------------------------------------------------------------------
# Cross-tenant isolation
# ---------------------------------------------------------------------------
class SLATenantIsolationTests(SLATestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.manager)

    def test_foreign_policy_detail_returns_404(self):
        foreign = SLAPolicy.all_objects.create(tenant=self.globex, name="Foreign")
        response = self.client.get(f"{POLICIES_URL}{foreign.id}/")
        self.assertEqual(response.status_code, 404)

    def test_listing_excludes_foreign_policies(self):
        self.make_policy(name="Mine")
        SLAPolicy.all_objects.create(tenant=self.globex, name="Theirs")
        response = self.client.get(POLICIES_URL)
        names = [row["name"] for row in response.json()["results"]]
        self.assertEqual(names, ["Mine"])

    def test_rls_migration_targets_every_sla_table(self):
        module = importlib.import_module(
            "apps.sla.migrations.0002_row_level_security"
        )
        for table in (
            "sla_businesshours",
            "sla_holidaycalendar",
            "sla_slapolicy",
            "sla_slainstance",
            "sla_escalationrule",
            "sla_escalationevent",
        ):
            self.assertIn(table, module.TENANT_TABLES)
        self.assertIn("app.current_tenant", module._PREDICATE)
