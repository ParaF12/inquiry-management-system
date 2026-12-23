"""Phase 5 — core inquiry (ticket) management tests.

Two layers are exercised:

* **Unit** — the pure service/model rules: the status state machine, ticket
  number allocation and per-tenant prefixing, and the priority configuration.
* **Integration** — the tenant-scoped API: CRUD, search/filter/sort/pagination,
  status transitions (via ``PATCH`` and the ``resolve``/``close`` actions), the
  status-history endpoint, tenant isolation, and — the security rule called out
  for this phase — a Customer can never see another Customer's inquiries.
"""

import importlib

from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.customers.models import Customer
from apps.inquiries import services
from apps.inquiries.models import (
    ALLOWED_TRANSITIONS,
    Inquiry,
    InquiryCategory,
    InquiryPriority,
    InquiryStatus,
    InquiryStatusHistory,
)
from apps.rbac.models import RoleCode
from apps.tenants.services import create_department
from tests.test_tenants import TenantTestCase

INQUIRIES_URL = "/api/v1/inquiries/"
CATEGORIES_URL = "/api/v1/inquiry-categories/"
PRIORITIES_URL = "/api/v1/inquiry-priorities/"


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------
class InquiryTestCase(TenantTestCase):
    """Two tenants, tenant members with distinct roles, and configuration."""

    def setUp(self):
        super().setUp()
        self.acme = self.make_tenant("acme")
        self.globex = self.make_tenant("globex")

        # --- acme members ---------------------------------------------------
        self.agent = self.make_user("agent@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(
            self.acme,
            self.agent,
            role_codes=[RoleCode.SUPPORT_AGENT],
            is_default=True,
        )
        self.manager = self.make_user("manager@acme.test", [RoleCode.MANAGER])
        self.add_member(
            self.acme,
            self.manager,
            role_codes=[RoleCode.MANAGER],
            is_default=True,
        )
        self.customer_a = self.make_user("cust.a@acme.test", [RoleCode.CUSTOMER])
        self.add_member(
            self.acme,
            self.customer_a,
            role_codes=[RoleCode.CUSTOMER],
            is_default=True,
        )
        self.customer_b = self.make_user("cust.b@acme.test", [RoleCode.CUSTOMER])
        self.add_member(
            self.acme,
            self.customer_b,
            role_codes=[RoleCode.CUSTOMER],
            is_default=True,
        )

        # --- globex member (foreign tenant) ---------------------------------
        self.globex_agent = self.make_user("agent@globex.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(
            self.globex,
            self.globex_agent,
            role_codes=[RoleCode.SUPPORT_AGENT],
            is_default=True,
        )

        # --- acme configuration & records -----------------------------------
        self.department = create_department(
            tenant=self.acme, name="Support", code="support"
        )
        self.category = services.create_category(
            tenant=self.acme, name="Billing", code="billing"
        )
        self.priority = services.create_priority(
            tenant=self.acme,
            name="High",
            code="high",
            level=3,
            is_default=True,
        )
        self.customer_record = Customer.all_objects.create(
            tenant=self.acme, name="Acme Customer", email="contact@acme.test"
        )

    def make_inquiry(self, tenant, subject="Default subject", actor=None, **kwargs):
        return services.create_inquiry(
            tenant=tenant, subject=subject, actor=actor, **kwargs
        )


# ---------------------------------------------------------------------------
# Unit — status state machine
# ---------------------------------------------------------------------------
class StatusStateMachineTests(TestCase):
    def test_same_status_is_always_allowed(self):
        for status in InquiryStatus.values:
            self.assertTrue(services.is_transition_allowed(status, status))

    def test_new_may_move_to_every_other_state(self):
        for target in (
            InquiryStatus.OPEN,
            InquiryStatus.PENDING,
            InquiryStatus.ON_HOLD,
            InquiryStatus.ESCALATED,
            InquiryStatus.RESOLVED,
            InquiryStatus.CLOSED,
        ):
            self.assertTrue(services.is_transition_allowed(InquiryStatus.NEW, target))

    def test_open_cannot_go_back_to_new(self):
        self.assertFalse(
            services.is_transition_allowed(InquiryStatus.OPEN, InquiryStatus.NEW)
        )

    def test_resolved_may_be_reopened_or_closed(self):
        self.assertTrue(
            services.is_transition_allowed(InquiryStatus.RESOLVED, InquiryStatus.OPEN)
        )
        self.assertTrue(
            services.is_transition_allowed(InquiryStatus.RESOLVED, InquiryStatus.CLOSED)
        )
        self.assertFalse(
            services.is_transition_allowed(InquiryStatus.RESOLVED, InquiryStatus.PENDING)
        )

    def test_closed_only_reopens(self):
        self.assertTrue(
            services.is_transition_allowed(InquiryStatus.CLOSED, InquiryStatus.OPEN)
        )
        self.assertFalse(
            services.is_transition_allowed(InquiryStatus.CLOSED, InquiryStatus.RESOLVED)
        )

    def test_every_state_is_declared_in_the_transition_map(self):
        for status in InquiryStatus.values:
            self.assertIn(status, ALLOWED_TRANSITIONS)


# ---------------------------------------------------------------------------
# Unit — services: ticket numbers, history, priorities
# ---------------------------------------------------------------------------
class InquiryServiceUnitTests(InquiryTestCase):
    def test_creation_allocates_sequential_ticket_numbers(self):
        first = self.make_inquiry(self.acme)
        second = self.make_inquiry(self.acme)
        self.assertEqual(first.ticket_number, "ACME-000001")
        self.assertEqual(second.ticket_number, "ACME-000002")

    def test_ticket_numbers_are_isolated_per_tenant(self):
        acme = self.make_inquiry(self.acme)
        globex = self.make_inquiry(self.globex)
        self.assertEqual(acme.ticket_number, "ACME-000001")
        self.assertEqual(globex.ticket_number, "GLOBEX-000001")

    def test_ticket_prefix_honours_tenant_configuration(self):
        tenant = self.make_tenant(
            "initech", settings={"tickets": {"prefix": "sup"}}
        )
        inquiry = self.make_inquiry(tenant)
        self.assertEqual(inquiry.ticket_number, "SUP-000001")

    def test_creation_records_initial_history_entry(self):
        inquiry = self.make_inquiry(self.acme, actor=self.agent)
        entry = InquiryStatusHistory.all_objects.get(inquiry=inquiry)
        self.assertEqual(entry.from_status, "")
        self.assertEqual(entry.to_status, InquiryStatus.NEW)
        self.assertEqual(entry.changed_by_id, self.agent.id)

    def test_invalid_transition_raises(self):
        inquiry = self.make_inquiry(self.acme)
        services.resolve_inquiry(inquiry, actor=self.agent)
        with self.assertRaises(services.InvalidStatusTransition):
            services.update_inquiry(
                inquiry, actor=self.agent, status=InquiryStatus.PENDING
            )

    def test_ensuring_default_priorities_is_idempotent(self):
        services.ensure_default_priorities(self.acme)
        first = services.ensure_default_priorities(self.acme)
        codes = {p.code for p in first}
        self.assertEqual(codes, {"low", "medium", "high", "urgent"})
        self.assertEqual(
            InquiryPriority.all_objects.filter(tenant=self.acme).count(), 4
        )

    def test_setting_a_default_priority_clears_the_previous_one(self):
        other = services.create_priority(
            tenant=self.acme, name="Urgent", code="urgent", level=4
        )
        services.set_default_priority(other)
        self.assertTrue(other.is_default)
        self.priority.refresh_from_db()
        self.assertFalse(self.priority.is_default)
        self.assertEqual(
            services.default_priority_for(self.acme).pk, other.pk
        )

    def test_reopening_clears_resolution_and_closure_timestamps(self):
        inquiry = self.make_inquiry(self.acme)
        services.close_inquiry(inquiry, actor=self.agent)
        self.assertIsNotNone(inquiry.closed_at)
        services.update_inquiry(inquiry, actor=self.agent, status=InquiryStatus.OPEN)
        self.assertIsNone(inquiry.resolved_at)
        self.assertIsNone(inquiry.closed_at)


# ---------------------------------------------------------------------------
# Unit — model invariants & constraints
# ---------------------------------------------------------------------------
class InquiryModelTests(InquiryTestCase):
    def test_ticket_number_is_unique_per_tenant(self):
        Inquiry.all_objects.create(tenant=self.acme, ticket_number="ACME-1", subject="A")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Inquiry.all_objects.create(
                    tenant=self.acme, ticket_number="ACME-1", subject="B"
                )

    def test_same_ticket_number_allowed_in_a_different_tenant(self):
        Inquiry.all_objects.create(tenant=self.acme, ticket_number="X-1", subject="A")
        # Must not raise: uniqueness is scoped to the tenant.
        Inquiry.all_objects.create(tenant=self.globex, ticket_number="X-1", subject="B")

    def test_category_code_is_unique_per_tenant(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                InquiryCategory.all_objects.create(
                    tenant=self.acme, name="Other", code="billing"
                )

    def test_is_closed_property_tracks_status(self):
        inquiry = self.make_inquiry(self.acme)
        self.assertFalse(inquiry.is_closed)
        services.close_inquiry(inquiry, actor=self.agent)
        self.assertTrue(inquiry.is_closed)

    def test_soft_deleted_inquiry_is_hidden_from_scoped_manager(self):
        inquiry = self.make_inquiry(self.acme)
        inquiry.delete()  # soft delete
        self.assertFalse(Inquiry.all_objects.alive().filter(pk=inquiry.pk).exists())


# ---------------------------------------------------------------------------
# Integration — inquiry CRUD, transitions, search/filter/sort/pagination
# ---------------------------------------------------------------------------
class InquiryApiTests(InquiryTestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.agent)

    def create_inquiry(self, **overrides):
        payload = {"subject": "Cannot log in"}
        payload.update(overrides)
        return self.client.post(INQUIRIES_URL, payload, format="json")

    def test_create_assigns_ticket_number_status_and_owner(self):
        response = self.create_inquiry(description="SSO loop")
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["ticket_number"], "ACME-000001")
        self.assertEqual(body["status"], InquiryStatus.NEW)
        self.assertEqual(body["created_by"]["email"], "agent@acme.test")

    def test_create_with_relations(self):
        response = self.create_inquiry(
            customer=str(self.customer_record.id),
            category=str(self.category.id),
            priority=str(self.priority.id),
            department=str(self.department.id),
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["category"]["id"], str(self.category.id))
        self.assertEqual(body["priority"]["id"], str(self.priority.id))
        self.assertEqual(body["department"]["id"], str(self.department.id))

    def test_create_requires_subject(self):
        response = self.client.post(INQUIRIES_URL, {}, format="json")
        self.assertEqual(response.status_code, 400)
        fields = [err["field"] for err in response.json()["errors"]]
        self.assertIn("subject", fields)

    def test_list_is_scoped_to_bound_tenant(self):
        self.create_inquiry(subject="One")
        self.create_inquiry(subject="Two")
        self.make_inquiry(self.globex, subject="Foreign")
        response = self.client.get(INQUIRIES_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 2)

    def test_retrieve_single_inquiry(self):
        created = self.create_inquiry().json()
        response = self.client.get(f"{INQUIRIES_URL}{created['id']}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], created["id"])

    def test_patch_updates_editable_fields(self):
        created = self.create_inquiry(subject="Old").json()
        response = self.client.patch(
            f"{INQUIRIES_URL}{created['id']}/",
            {"subject": "New", "description": "updated"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["subject"], "New")

    def test_patch_valid_status_transition_records_history(self):
        created = self.create_inquiry().json()
        response = self.client.patch(
            f"{INQUIRIES_URL}{created['id']}/",
            {"status": InquiryStatus.OPEN},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["status"], InquiryStatus.OPEN)
        history = self.client.get(f"{INQUIRIES_URL}{created['id']}/history/").json()
        to_statuses = [row["to_status"] for row in history["results"]]
        self.assertIn(InquiryStatus.OPEN, to_statuses)

    def test_patch_invalid_status_transition_returns_400(self):
        created = self.create_inquiry().json()
        self.client.post(f"{INQUIRIES_URL}{created['id']}/resolve/", {}, format="json")
        response = self.client.patch(
            f"{INQUIRIES_URL}{created['id']}/",
            {"status": InquiryStatus.PENDING},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        fields = [err["field"] for err in response.json()["errors"]]
        self.assertIn("status", fields)

    def test_resolve_action_stamps_resolved_at(self):
        created = self.create_inquiry().json()
        response = self.client.post(
            f"{INQUIRIES_URL}{created['id']}/resolve/",
            {"note": "Fixed"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["status"], InquiryStatus.RESOLVED)
        self.assertIsNotNone(body["resolved_at"])

    def test_close_action_stamps_closed_at(self):
        created = self.create_inquiry().json()
        response = self.client.post(
            f"{INQUIRIES_URL}{created['id']}/close/", {}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["status"], InquiryStatus.CLOSED)
        self.assertIsNotNone(body["closed_at"])

    def test_resolve_after_close_is_rejected(self):
        created = self.create_inquiry().json()
        self.client.post(f"{INQUIRIES_URL}{created['id']}/close/", {}, format="json")
        response = self.client.post(
            f"{INQUIRIES_URL}{created['id']}/resolve/", {}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_history_endpoint_lists_creation_entry(self):
        created = self.create_inquiry().json()
        response = self.client.get(f"{INQUIRIES_URL}{created['id']}/history/")
        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["to_status"], InquiryStatus.NEW)
        self.assertEqual(results[0]["from_status"], "")

    def test_search_by_subject(self):
        self.create_inquiry(subject="Printer is broken")
        self.create_inquiry(subject="Login issue")
        response = self.client.get(f"{INQUIRIES_URL}?search=Printer")
        self.assertEqual(response.json()["count"], 1)

    def test_filter_by_status(self):
        keep = self.create_inquiry(subject="Open one").json()
        self.create_inquiry(subject="Still new")
        self.client.post(f"{INQUIRIES_URL}{keep['id']}/resolve/", {}, format="json")
        response = self.client.get(f"{INQUIRIES_URL}?status={InquiryStatus.RESOLVED}")
        self.assertEqual(response.json()["count"], 1)

    def test_ordering_by_ticket_number(self):
        self.create_inquiry(subject="First")
        self.create_inquiry(subject="Second")
        response = self.client.get(f"{INQUIRIES_URL}?ordering=ticket_number")
        numbers = [row["ticket_number"] for row in response.json()["results"]]
        self.assertEqual(numbers, ["ACME-000001", "ACME-000002"])

    def test_pagination_limits_page_size(self):
        for i in range(12):
            self.make_inquiry(self.acme, subject=f"Ticket {i}")
        response = self.client.get(f"{INQUIRIES_URL}?page_size=10")
        body = response.json()
        self.assertEqual(body["count"], 12)
        self.assertEqual(len(body["results"]), 10)
        self.assertIsNotNone(body["next"])

    def test_delete_requires_manager(self):
        created = self.create_inquiry().json()
        self.assertEqual(
            self.client.delete(f"{INQUIRIES_URL}{created['id']}/").status_code, 403
        )
        self.auth(self.manager)
        self.assertEqual(
            self.client.delete(f"{INQUIRIES_URL}{created['id']}/").status_code, 204
        )


# ---------------------------------------------------------------------------
# Integration — tenant isolation
# ---------------------------------------------------------------------------
class InquiryTenantIsolationTests(InquiryTestCase):
    def setUp(self):
        super().setUp()
        # A manager bound to acme; a foreign inquiry lives in globex.
        self.auth(self.manager)
        self.acme_inquiry = self.make_inquiry(self.acme, subject="Acme ticket")
        self.globex_inquiry = self.make_inquiry(self.globex, subject="Globex ticket")
        self.globex_category = services.create_category(
            tenant=self.globex, name="Foreign", code="foreign"
        )
        self.globex_customer = Customer.all_objects.create(
            tenant=self.globex, name="Globex Customer", email="c@globex.test"
        )

    def test_list_excludes_foreign_tenant_inquiries(self):
        response = self.client.get(INQUIRIES_URL)
        subjects = [row["subject"] for row in response.json()["results"]]
        self.assertEqual(subjects, ["Acme ticket"])

    def test_foreign_inquiry_detail_returns_404(self):
        response = self.client.get(f"{INQUIRIES_URL}{self.globex_inquiry.id}/")
        self.assertEqual(response.status_code, 404)

    def test_foreign_inquiry_history_returns_404(self):
        response = self.client.get(f"{INQUIRIES_URL}{self.globex_inquiry.id}/history/")
        self.assertEqual(response.status_code, 404)

    def test_cannot_reference_foreign_category(self):
        response = self.client.post(
            INQUIRIES_URL,
            {"subject": "Bad", "category": str(self.globex_category.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_cannot_reference_foreign_customer(self):
        response = self.client.post(
            INQUIRIES_URL,
            {"subject": "Bad", "customer": str(self.globex_customer.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_assigned_agent_must_be_a_tenant_member(self):
        response = self.client.post(
            INQUIRIES_URL,
            {"subject": "Bad", "assigned_agent": str(self.globex_agent.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_foreign_tenant_header_is_rejected(self):
        response = self.client.get(
            INQUIRIES_URL, HTTP_X_TENANT_ID=str(self.globex.id)
        )
        self.assertEqual(response.status_code, 403)

    def test_user_without_membership_is_forbidden(self):
        self.auth(self.make_user("stranger@example.com", [RoleCode.CUSTOMER]))
        self.assertEqual(self.client.get(INQUIRIES_URL).status_code, 403)


# ---------------------------------------------------------------------------
# Integration — customers may not see other customers' inquiries
# ---------------------------------------------------------------------------
class CustomerVisibilityTests(InquiryTestCase):
    def setUp(self):
        super().setUp()
        # Customer A raises one inquiry; Customer B raises another.
        self.auth(self.customer_a)
        self.a_inquiry = self.client.post(
            INQUIRIES_URL, {"subject": "A's issue"}, format="json"
        ).json()
        self.auth(self.customer_b)
        self.b_inquiry = self.client.post(
            INQUIRIES_URL, {"subject": "B's issue"}, format="json"
        ).json()

    def test_customer_only_sees_own_inquiries(self):
        self.auth(self.customer_a)
        response = self.client.get(INQUIRIES_URL)
        subjects = [row["subject"] for row in response.json()["results"]]
        self.assertEqual(subjects, ["A's issue"])

    def test_customer_can_retrieve_own_inquiry(self):
        self.auth(self.customer_a)
        response = self.client.get(f"{INQUIRIES_URL}{self.a_inquiry['id']}/")
        self.assertEqual(response.status_code, 200)

    def test_customer_cannot_retrieve_another_customers_inquiry(self):
        self.auth(self.customer_a)
        response = self.client.get(f"{INQUIRIES_URL}{self.b_inquiry['id']}/")
        self.assertEqual(response.status_code, 404)

    def test_customer_cannot_read_another_customers_history(self):
        self.auth(self.customer_a)
        response = self.client.get(f"{INQUIRIES_URL}{self.b_inquiry['id']}/history/")
        self.assertEqual(response.status_code, 404)

    def test_support_agent_sees_every_inquiry(self):
        self.auth(self.agent)
        response = self.client.get(INQUIRIES_URL)
        self.assertEqual(response.json()["count"], 2)

    def test_customer_cannot_modify_or_resolve_inquiries(self):
        self.auth(self.customer_a)
        self.assertEqual(
            self.client.patch(
                f"{INQUIRIES_URL}{self.a_inquiry['id']}/",
                {"subject": "hacked"},
                format="json",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"{INQUIRIES_URL}{self.a_inquiry['id']}/resolve/",
                {},
                format="json",
            ).status_code,
            403,
        )


# ---------------------------------------------------------------------------
# Integration — category & priority configuration endpoints
# ---------------------------------------------------------------------------
class InquiryConfigApiTests(InquiryTestCase):
    def test_manager_can_create_category(self):
        self.auth(self.manager)
        response = self.client.post(
            CATEGORIES_URL,
            {"name": "Bug", "code": "Bug"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["code"], "bug")  # normalised to lower-case

    def test_duplicate_category_code_is_rejected(self):
        self.auth(self.manager)
        response = self.client.post(
            CATEGORIES_URL, {"name": "Billing again", "code": "billing"}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_agent_cannot_create_category(self):
        self.auth(self.agent)
        response = self.client.post(
            CATEGORIES_URL, {"name": "Bug", "code": "bug"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_customer_can_list_categories(self):
        self.auth(self.customer_a)
        response = self.client.get(CATEGORIES_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)

    def test_creating_a_default_priority_keeps_only_one_default(self):
        self.auth(self.manager)
        response = self.client.post(
            PRIORITIES_URL,
            {"name": "Urgent", "code": "urgent", "level": 4, "is_default": True},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        defaults = InquiryPriority.all_objects.filter(
            tenant=self.acme, is_default=True
        )
        self.assertEqual(defaults.count(), 1)
        self.assertEqual(defaults.first().code, "urgent")


# ---------------------------------------------------------------------------
# PostgreSQL Row-Level Security coverage for the new tables
# ---------------------------------------------------------------------------
class InquiryRlsTests(TestCase):
    def test_rls_migration_targets_inquiry_tables(self):
        module = importlib.import_module(
            "apps.inquiries.migrations.0002_row_level_security"
        )
        for table in (
            "inquiries_inquiry",
            "inquiries_inquirycategory",
            "inquiries_inquirypriority",
            "inquiries_inquirystatushistory",
        ):
            self.assertIn(table, module.TENANT_TABLES)
        self.assertIn("app.current_tenant", module._PREDICATE)
