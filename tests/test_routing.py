"""Phase 7 — agent assignment & routing engine tests.

Layers exercised:

* **Unit** — each automatic strategy (Round Robin, Least Workload, Skill-Based)
  and manual assignment/reassignment, plus the eligibility rules (availability,
  workload capacity, department, language) and the duplicate-assignment guard.
* **Integration** — the tenant-scoped API: assignment actions, the assignment
  history endpoint, agent configuration CRUD, RBAC (a plain agent cannot manage
  profiles / customers cannot assign), and cross-tenant isolation.
"""

from datetime import time as dtime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.inquiries import services as inquiry_services
from apps.rbac.models import RoleCode
from apps.routing import selectors, services
from apps.routing.models import (
    AgentSkill,
    AgentStatus,
    AssignmentHistory,
    AssignmentStrategy,
)
from apps.routing.signals import agent_assigned
from apps.tenants.services import create_department
from tests.test_tenants import TenantTestCase

PROFILES_URL = "/api/v1/agent-profiles/"
SKILLS_URL = "/api/v1/agent-skills/"


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------
class RoutingTestCase(TenantTestCase):
    """Two tenants, several agents, a department and an inquiry category."""

    def setUp(self):
        super().setUp()
        self.acme = self.make_tenant("acme")
        self.globex = self.make_tenant("globex")

        self.manager = self.make_user("manager@acme.test", [RoleCode.MANAGER])
        self.add_member(self.acme, self.manager, role_codes=[RoleCode.MANAGER])

        self.agent1 = self.make_user("a1@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(self.acme, self.agent1, role_codes=[RoleCode.SUPPORT_AGENT])
        self.agent2 = self.make_user("a2@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(self.acme, self.agent2, role_codes=[RoleCode.SUPPORT_AGENT])
        self.agent3 = self.make_user("a3@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(self.acme, self.agent3, role_codes=[RoleCode.SUPPORT_AGENT])

        self.customer = self.make_user("cust@acme.test", [RoleCode.CUSTOMER])
        self.add_member(self.acme, self.customer, role_codes=[RoleCode.CUSTOMER])

        # Foreign-tenant agent (must never be assignable in acme).
        self.globex_agent = self.make_user(
            "a1@globex.test", [RoleCode.SUPPORT_AGENT]
        )
        self.add_member(
            self.globex, self.globex_agent, role_codes=[RoleCode.SUPPORT_AGENT]
        )

        self.department = create_department(
            tenant=self.acme, name="Support", code="support"
        )
        self.category = inquiry_services.create_category(
            tenant=self.acme, name="Billing", code="billing"
        )

        # Routing profiles for the three acme agents.
        self.profile1 = self.make_profile(self.agent1)
        self.profile2 = self.make_profile(self.agent2)
        self.profile3 = self.make_profile(self.agent3)

    # -- helpers ---------------------------------------------------------
    def make_profile(self, user, department=None, **kwargs):
        return services.create_agent_profile(
            tenant=self.acme,
            user=user,
            department=self.department if department is None else department,
            **kwargs,
        )

    def make_inquiry(self, **kwargs):
        kwargs.setdefault("tenant", self.acme)
        kwargs.setdefault("subject", "Subject")
        return inquiry_services.create_inquiry(**kwargs)


# ---------------------------------------------------------------------------
# Manual assignment
# ---------------------------------------------------------------------------
class ManualAssignmentTests(RoutingTestCase):
    def test_manual_assignment_sets_agent_and_records_history(self):
        inquiry = self.make_inquiry()
        history = services.assign_inquiry(
            inquiry, agent=self.agent1, actor=self.manager, note="picked"
        )
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.assigned_agent, self.agent1)
        self.assertEqual(history.strategy, AssignmentStrategy.MANUAL)
        self.assertTrue(history.is_current)
        self.assertEqual(history.assigned_by, self.manager)
        self.assertEqual(history.note, "picked")

    def test_assigning_the_same_agent_twice_is_rejected(self):
        inquiry = self.make_inquiry()
        services.assign_inquiry(inquiry, agent=self.agent1, actor=self.manager)
        with self.assertRaises(services.AlreadyAssigned):
            services.assign_inquiry(inquiry, agent=self.agent1, actor=self.manager)

    def test_assigning_a_foreign_tenant_agent_is_rejected(self):
        inquiry = self.make_inquiry()
        with self.assertRaises(services.AssignmentError):
            services.assign_inquiry(inquiry, agent=self.globex_agent, actor=self.manager)

    def test_reassignment_requires_an_existing_assignment(self):
        inquiry = self.make_inquiry()
        with self.assertRaises(services.AssignmentError):
            services.reassign_inquiry(inquiry, agent=self.agent1, actor=self.manager)

    def test_reassignment_records_previous_agent_and_flips_current(self):
        inquiry = self.make_inquiry()
        services.assign_inquiry(inquiry, agent=self.agent1, actor=self.manager)
        services.reassign_inquiry(inquiry, agent=self.agent2, actor=self.manager)

        inquiry.refresh_from_db()
        self.assertEqual(inquiry.assigned_agent, self.agent2)
        rows = list(
            AssignmentHistory.all_objects.filter(inquiry=inquiry).order_by(
                "created_at"
            )
        )
        self.assertEqual(len(rows), 2)
        self.assertFalse(rows[0].is_current)
        self.assertTrue(rows[1].is_current)
        self.assertEqual(rows[1].previous_agent, self.agent1)


# ---------------------------------------------------------------------------
# Round Robin
# ---------------------------------------------------------------------------
class RoundRobinTests(RoutingTestCase):
    def test_assigns_each_agent_once_before_repeating(self):
        chosen = []
        for _ in range(3):
            inquiry = self.make_inquiry()
            history = services.auto_assign_inquiry(
                inquiry, strategy=AssignmentStrategy.ROUND_ROBIN
            )
            chosen.append(history.agent)

        self.assertEqual(len(set(chosen)), 3)
        self.assertEqual(set(chosen), {self.agent1, self.agent2, self.agent3})

    def test_returning_agent_is_reused_after_a_full_rotation(self):
        order = []
        for _ in range(4):
            inquiry = self.make_inquiry()
            history = services.auto_assign_inquiry(
                inquiry, strategy=AssignmentStrategy.ROUND_ROBIN
            )
            order.append(history.agent)
        # The 4th pick returns to the agent chosen first.
        self.assertEqual(order[0], order[3])


# ---------------------------------------------------------------------------
# Least Workload
# ---------------------------------------------------------------------------
class LeastWorkloadTests(RoutingTestCase):
    def test_picks_the_least_loaded_agent(self):
        busy = self.make_inquiry()
        services.assign_inquiry(busy, agent=self.agent1, actor=self.manager)

        inquiry = self.make_inquiry()
        history = services.auto_assign_inquiry(
            inquiry, strategy=AssignmentStrategy.LEAST_WORKLOAD
        )
        self.assertIn(history.agent, (self.agent2, self.agent3))

    def test_agents_at_capacity_are_skipped(self):
        # Every agent may hold exactly one active inquiry.
        for profile in (self.profile1, self.profile2, self.profile3):
            profile.max_concurrent_inquiries = 1
            profile.save()

        for _ in range(3):
            services.auto_assign_inquiry(
                self.make_inquiry(), strategy=AssignmentStrategy.LEAST_WORKLOAD
            )

        # All three agents are now full -> nothing is eligible.
        with self.assertRaises(services.NoEligibleAgent):
            services.auto_assign_inquiry(
                self.make_inquiry(), strategy=AssignmentStrategy.LEAST_WORKLOAD
            )


# ---------------------------------------------------------------------------
# Skill-Based Routing
# ---------------------------------------------------------------------------
class SkillBasedTests(RoutingTestCase):
    def test_highest_skill_proficiency_wins(self):
        services.create_agent_skill(
            tenant=self.acme, agent=self.profile1, code="billing", proficiency=5
        )
        services.create_agent_skill(
            tenant=self.acme, agent=self.profile2, code="billing", proficiency=1
        )

        inquiry = self.make_inquiry(category=self.category)
        history = services.auto_assign_inquiry(
            inquiry, strategy=AssignmentStrategy.SKILL_BASED
        )
        self.assertEqual(history.agent, self.agent1)

    def test_falls_back_to_an_agent_without_the_skill(self):
        services.create_agent_skill(
            tenant=self.acme, agent=self.profile2, code="billing", proficiency=3
        )
        inquiry = self.make_inquiry(category=self.category)
        history = services.auto_assign_inquiry(
            inquiry, strategy=AssignmentStrategy.SKILL_BASED
        )
        self.assertEqual(history.agent, self.agent2)


# ---------------------------------------------------------------------------
# Eligibility rules
# ---------------------------------------------------------------------------
class EligibilityTests(RoutingTestCase):
    def test_unavailable_agents_are_excluded_from_auto_assignment(self):
        self.profile1.status = AgentStatus.OFFLINE
        self.profile1.save()
        self.profile2.delete()
        self.profile3.delete()

        inquiry = self.make_inquiry()
        with self.assertRaises(services.NoEligibleAgent):
            services.auto_assign_inquiry(
                inquiry, strategy=AssignmentStrategy.ROUND_ROBIN
            )

    def test_agents_opted_out_of_auto_assignment_are_excluded(self):
        self.profile1.accepts_auto_assignment = False
        self.profile1.save()
        self.profile2.delete()
        self.profile3.delete()

        inquiry = self.make_inquiry()
        with self.assertRaises(services.NoEligibleAgent):
            services.auto_assign_inquiry(
                inquiry, strategy=AssignmentStrategy.ROUND_ROBIN
            )

    def test_department_constrains_the_candidate_pool(self):
        other_department = create_department(
            tenant=self.acme, name="Sales", code="sales"
        )
        self.profile1.department = other_department
        self.profile1.save()

        inquiry = self.make_inquiry(department=self.department)
        history = services.auto_assign_inquiry(
            inquiry, strategy=AssignmentStrategy.ROUND_ROBIN
        )
        self.assertNotEqual(history.agent, self.agent1)

    def test_language_constrains_the_candidate_pool(self):
        self.profile1.languages = ["my"]
        self.profile1.save()
        self.profile2.languages = ["my"]
        self.profile2.save()
        self.profile3.languages = ["en"]
        self.profile3.save()

        inquiry = self.make_inquiry(language="my")
        history = services.auto_assign_inquiry(
            inquiry, strategy=AssignmentStrategy.ROUND_ROBIN
        )
        self.assertIn(history.agent, (self.agent1, self.agent2))

    def test_within_availability_uses_windows_when_present(self):
        today = timezone.localtime().weekday()
        tomorrow = (today + 1) % 7

        # No windows -> always reachable.
        self.assertTrue(selectors.is_within_availability(self.profile1))

        services.create_agent_availability(
            tenant=self.acme,
            agent=self.profile1,
            weekday=tomorrow,
            start_time=dtime(0, 0),
            end_time=dtime(23, 59),
        )
        # Only a non-today window exists -> not reachable right now.
        self.assertFalse(selectors.is_within_availability(self.profile1))

    def test_inactive_profiles_are_excluded(self):
        self.profile1.is_active = False
        self.profile1.save()
        self.profile2.delete()
        self.profile3.delete()
        inquiry = self.make_inquiry()
        with self.assertRaises(services.NoEligibleAgent):
            services.auto_assign_inquiry(
                inquiry, strategy=AssignmentStrategy.ROUND_ROBIN
            )


# ---------------------------------------------------------------------------
# Duplicate-assignment protection (database level)
# ---------------------------------------------------------------------------
class DuplicateGuardTests(RoutingTestCase):
    def test_two_current_assignments_for_one_inquiry_are_impossible(self):
        inquiry = self.make_inquiry()
        AssignmentHistory.all_objects.create(
            tenant=self.acme, inquiry=inquiry, agent=self.agent1, is_current=True
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                AssignmentHistory.all_objects.create(
                    tenant=self.acme,
                    inquiry=inquiry,
                    agent=self.agent2,
                    is_current=True,
                )

    def test_at_most_one_current_row_survives_reassignments(self):
        inquiry = self.make_inquiry()
        services.assign_inquiry(inquiry, agent=self.agent1, actor=self.manager)
        services.reassign_inquiry(inquiry, agent=self.agent2, actor=self.manager)
        services.reassign_inquiry(inquiry, agent=self.agent3, actor=self.manager)
        currents = AssignmentHistory.all_objects.filter(
            inquiry=inquiry, is_current=True
        )
        self.assertEqual(currents.count(), 1)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------
class AssignmentEventTests(RoutingTestCase):
    def test_agent_assigned_event_is_emitted(self):
        captured = {}

        def receiver(sender, inquiry, agent, previous_agent, strategy, **kwargs):
            captured["agent"] = agent
            captured["strategy"] = strategy
            captured["previous_agent"] = previous_agent

        agent_assigned.connect(receiver)
        self.addCleanup(agent_assigned.disconnect, receiver)

        inquiry = self.make_inquiry()
        services.assign_inquiry(inquiry, agent=self.agent1, actor=self.manager)
        services.reassign_inquiry(inquiry, agent=self.agent2, actor=self.manager)

        self.assertEqual(captured["agent"], self.agent2)
        self.assertEqual(captured["previous_agent"], self.agent1)
        self.assertEqual(captured["strategy"], AssignmentStrategy.MANUAL)


# ---------------------------------------------------------------------------
# API integration
# ---------------------------------------------------------------------------
class AssignAPITests(RoutingTestCase):
    def setUp(self):
        super().setUp()
        self.inquiry = self.make_inquiry(category=self.category)

    def assign_url(self, inquiry=None):
        return f"/api/v1/inquiries/{(inquiry or self.inquiry).id}/assign/"

    def reassign_url(self, inquiry=None):
        return f"/api/v1/inquiries/{(inquiry or self.inquiry).id}/reassign/"

    def history_url(self, inquiry=None):
        return f"/api/v1/inquiries/{(inquiry or self.inquiry).id}/assignment-history/"

    def test_agent_can_manually_assign(self):
        self.auth(self.agent2)
        response = self.client.post(
            self.assign_url(),
            {"strategy": "manual", "agent": str(self.agent1.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.inquiry.refresh_from_db()
        self.assertEqual(self.inquiry.assigned_agent, self.agent1)

    def test_duplicate_manual_assignment_returns_conflict(self):
        self.auth(self.agent1)
        payload = {"strategy": "manual", "agent": str(self.agent1.id)}
        first = self.client.post(self.assign_url(), payload, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        second = self.client.post(self.assign_url(), payload, format="json")
        self.assertEqual(second.status_code, 409, second.data)

    def test_round_robin_via_api(self):
        self.auth(self.agent1)
        response = self.client.post(
            self.assign_url(), {"strategy": "round_robin"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["strategy"], "round_robin")

    def test_manual_without_agent_is_rejected(self):
        self.auth(self.agent1)
        response = self.client.post(
            self.assign_url(), {"strategy": "manual"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_reassign_action_moves_the_ticket(self):
        services.assign_inquiry(self.inquiry, agent=self.agent1, actor=self.manager)
        self.auth(self.agent1)
        response = self.client.post(
            self.reassign_url(), {"agent": str(self.agent2.id)}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.inquiry.refresh_from_db()
        self.assertEqual(self.inquiry.assigned_agent, self.agent2)

    def test_assignment_history_is_returned(self):
        services.assign_inquiry(self.inquiry, agent=self.agent1, actor=self.manager)
        services.reassign_inquiry(self.inquiry, agent=self.agent2, actor=self.manager)
        self.auth(self.agent1)
        response = self.client.get(self.history_url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)

    def test_customer_cannot_assign(self):
        self.auth(self.customer)
        response = self.client.post(
            self.assign_url(),
            {"strategy": "manual", "agent": str(self.agent1.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_cross_tenant_assignment_returns_404(self):
        globex_inquiry = self.make_inquiry(tenant=self.globex, subject="Globex")
        self.auth(self.agent1)  # acme agent
        response = self.client.post(
            self.assign_url(globex_inquiry),
            {"strategy": "manual", "agent": str(self.agent1.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 404)


class AgentProfileAPITests(RoutingTestCase):
    def test_manager_can_create_an_agent_profile(self):
        new_agent = self.make_user("a4@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(self.acme, new_agent, role_codes=[RoleCode.SUPPORT_AGENT])
        self.auth(self.manager)
        response = self.client.post(
            PROFILES_URL,
            {"user": str(new_agent.id), "department": str(self.department.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["current_workload"], 0)

    def test_duplicate_profile_for_a_member_is_rejected(self):
        self.auth(self.manager)
        response = self.client.post(
            PROFILES_URL, {"user": str(self.agent1.id)}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_plain_agent_cannot_create_a_profile(self):
        new_agent = self.make_user("a5@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(self.acme, new_agent, role_codes=[RoleCode.SUPPORT_AGENT])
        self.auth(self.agent1)
        response = self.client.post(
            PROFILES_URL, {"user": str(new_agent.id)}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_agent_can_list_profiles(self):
        self.auth(self.agent1)
        response = self.client.get(PROFILES_URL)
        self.assertEqual(response.status_code, 200)

    def test_creating_a_skill_via_api(self):
        self.auth(self.manager)
        response = self.client.post(
            SKILLS_URL,
            {
                "agent": str(self.profile1.id),
                "code": "billing",
                "proficiency": 4,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(
            AgentSkill.all_objects.filter(agent=self.profile1, code="billing").exists()
        )
