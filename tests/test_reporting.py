"""Phase 11 — Enterprise Reporting & Analytics tests.

Covers the ``/api/v1/reports/`` surface end-to-end:

* **Overview** — status counts, open-work total, SLA compliance/breach counts
  and the average response/resolution-time aggregates.
* **Filters** — date range, department, agent, priority and status each narrow
  every report consistently.
* **Agent workload & department performance** — grouping, ordering and the
  Team-Leader-and-above restriction (plain agents get 403).
* **SLA report** — compliance percent, breach counts, attainment rates.
* **Exports** — CSV and XLSX payloads honour the same filters.
* **Access control** — unauthenticated 401, customer 403, agent self-scoping,
  and cross-tenant isolation.
"""

import zipfile
from datetime import timedelta
from io import BytesIO

from django.utils import timezone

from apps.communications import services as comm_services
from apps.communications.models import MessageType
from apps.inquiries import services as inquiry_services
from apps.inquiries.models import InquiryStatus
from apps.rbac.models import RoleCode
from apps.sla import services as sla_services
from apps.sla.models import SLAInstanceStatus, SLAPolicy
from apps.tenants.context import clear_current_tenant, set_current_tenant
from apps.tenants.models import Department
from tests.test_tenants import TenantTestCase

OVERVIEW_URL = "/api/v1/reports/overview/"
INQUIRIES_URL = "/api/v1/reports/inquiries/"
WORKLOAD_URL = "/api/v1/reports/agent-workload/"
DEPARTMENTS_URL = "/api/v1/reports/department-performance/"
SLA_URL = "/api/v1/reports/sla/"


class ReportTestCase(TenantTestCase):
    """Two tenants with a manager, two agents and a customer each."""

    def setUp(self):
        super().setUp()
        self.acme = self.make_tenant("acme")
        self.globex = self.make_tenant("globex")

        self.manager = self.make_user("mgr@acme.test", [RoleCode.MANAGER])
        self.add_member(self.acme, self.manager, role_codes=[RoleCode.MANAGER])

        self.leader = self.make_user("lead@acme.test", [RoleCode.TEAM_LEADER])
        self.add_member(self.acme, self.leader, role_codes=[RoleCode.TEAM_LEADER])

        self.agent = self.make_user("agent@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(
            self.acme, self.agent, role_codes=[RoleCode.SUPPORT_AGENT]
        )

        self.agent2 = self.make_user("agent2@acme.test", [RoleCode.SUPPORT_AGENT])
        self.add_member(
            self.acme, self.agent2, role_codes=[RoleCode.SUPPORT_AGENT]
        )

        self.customer_user = self.make_user("cust@acme.test", [RoleCode.CUSTOMER])
        self.add_member(
            self.acme, self.customer_user, role_codes=[RoleCode.CUSTOMER]
        )

        self.globex_manager = self.make_user(
            "mgr@globex.test", [RoleCode.MANAGER]
        )
        self.add_member(
            self.globex, self.globex_manager, role_codes=[RoleCode.MANAGER]
        )

        self.department = Department.all_objects.create(
            tenant=self.acme, name="Support", code="support"
        )
        self.priority = inquiry_services.create_priority(
            tenant=self.acme, name="High", code="high", level=3
        )
        self.policy = SLAPolicy.all_objects.create(
            tenant=self.acme,
            name="Default",
            first_response_minutes=60,
            resolution_minutes=480,
            is_default=True,
        )

    # -- helpers ---------------------------------------------------------
    def make_inquiry(self, tenant=None, **kwargs):
        kwargs.setdefault("tenant", tenant or self.acme)
        kwargs.setdefault("subject", "Subject")
        return inquiry_services.create_inquiry(**kwargs)

    def agent_reply(self, inquiry, sender=None):
        """Post an agent reply with the tenant context bound (as a request)."""
        token = set_current_tenant(inquiry.tenant)
        try:
            return comm_services.post_message(
                inquiry=inquiry,
                sender=sender or self.agent,
                content="Working on it.",
                message_type=MessageType.AGENT_REPLY,
            )
        finally:
            clear_current_tenant(token)

    def breach_instance(self, inquiry):
        """Start an SLA clock for ``inquiry`` and mark it breached."""
        instance = sla_services.start_sla(inquiry, policy=self.policy)
        instance.first_response_breached = True
        instance.resolution_breached = True
        instance.status = SLAInstanceStatus.BREACHED
        instance.breached_at = timezone.now()
        instance.save()
        return instance


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
class OverviewReportTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.manager)

    def test_overview_counts_every_status(self):
        self.make_inquiry(status=InquiryStatus.NEW)
        self.make_inquiry(status=InquiryStatus.OPEN)
        self.make_inquiry(status=InquiryStatus.PENDING)
        self.make_inquiry(status=InquiryStatus.RESOLVED)
        self.make_inquiry(status=InquiryStatus.CLOSED)

        data = self.client.get(OVERVIEW_URL).json()
        self.assertEqual(data["total"], 5)
        self.assertEqual(data["by_status"]["new"], 1)
        self.assertEqual(data["by_status"]["open"], 1)
        self.assertEqual(data["by_status"]["pending"], 1)
        self.assertEqual(data["by_status"]["resolved"], 1)
        self.assertEqual(data["by_status"]["closed"], 1)
        # NEW + OPEN + PENDING (+ on_hold/escalated) count as open work.
        self.assertEqual(data["open_work"], 3)

    def test_overview_response_and_resolution_times(self):
        inquiry = self.make_inquiry()
        self.agent_reply(inquiry)
        inquiry_services.resolve_inquiry(inquiry, actor=self.manager)

        data = self.client.get(OVERVIEW_URL).json()
        self.assertIsNotNone(data["average_response_seconds"])
        self.assertGreaterEqual(data["average_response_seconds"], 0)
        self.assertIsNotNone(data["average_resolution_seconds"])
        self.assertGreaterEqual(data["average_resolution_seconds"], 0)

    def test_overview_sla_metrics(self):
        breached = self.make_inquiry(subject="breached")
        healthy = self.make_inquiry(subject="healthy")
        self.breach_instance(breached)
        instance = sla_services.start_sla(healthy, policy=self.policy)
        instance.status = SLAInstanceStatus.MET
        instance.resolved_at = timezone.now()
        instance.save()

        data = self.client.get(OVERVIEW_URL).json()
        self.assertEqual(data["sla_total_instances"], 2)
        self.assertEqual(data["sla_breaches"], 1)
        self.assertEqual(data["sla_compliance_percent"], 50.0)

    def test_overview_empty_tenant_returns_nulls_not_errors(self):
        data = self.client.get(OVERVIEW_URL).json()
        self.assertEqual(data["total"], 0)
        self.assertIsNone(data["sla_compliance_percent"])
        self.assertIsNone(data["average_response_seconds"])


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
class ReportFilterTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.manager)
        self.today = self.make_inquiry(
            subject="today",
            department=self.department,
            priority=self.priority,
            assigned_agent=self.agent,
        )
        self.other = self.make_inquiry(
            subject="other",
            department=self.department,
            assigned_agent=self.agent2,
        )

    def test_status_filter(self):
        response = self.client.get(f"{INQUIRIES_URL}?status=open")
        self.assertEqual(response.status_code, 200)
        # Neither fixture is open; create one to prove the filter works.
        self.make_inquiry(status=InquiryStatus.OPEN)
        data = self.client.get(f"{INQUIRIES_URL}?status=open").json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["status"], "open")

    def test_agent_filter(self):
        data = self.client.get(
            f"{INQUIRIES_URL}?agent={self.agent.pk}"
        ).json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["ticket_number"], self.today.ticket_number)

    def test_department_filter(self):
        data = self.client.get(
            f"{INQUIRIES_URL}?department={self.department.pk}"
        ).json()
        self.assertEqual(data["count"], 2)

    def test_priority_filter(self):
        data = self.client.get(
            f"{INQUIRIES_URL}?priority={self.priority.pk}"
        ).json()
        self.assertEqual(data["count"], 1)

    def test_date_range_filter(self):
        tomorrow = (timezone.now() + timedelta(days=1)).date().isoformat()
        data = self.client.get(f"{INQUIRIES_URL}?date_from={tomorrow}").json()
        self.assertEqual(data["count"], 0)

        today = timezone.now().date().isoformat()
        data = self.client.get(
            f"{INQUIRIES_URL}?date_from={today}&date_to={today}"
        ).json()
        self.assertEqual(data["count"], 2)

    def test_invalid_status_is_a_400(self):
        response = self.client.get(f"{INQUIRIES_URL}?status=bogus")
        self.assertEqual(response.status_code, 400)

    def test_invalid_date_is_a_400(self):
        response = self.client.get(f"{INQUIRIES_URL}?date_from=not-a-date")
        self.assertEqual(response.status_code, 400)

    def test_filters_apply_to_overview_and_sla(self):
        self.breach_instance(self.today)
        sla_data = self.client.get(
            f"{SLA_URL}?agent={self.agent.pk}"
        ).json()
        self.assertEqual(sla_data["breached"], 1)
        sla_data = self.client.get(
            f"{SLA_URL}?agent={self.agent2.pk}"
        ).json()
        self.assertEqual(sla_data["breached"], 0)


# ---------------------------------------------------------------------------
# Agent workload & department performance
# ---------------------------------------------------------------------------
class WorkloadAndDepartmentTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        for _ in range(3):
            self.make_inquiry(assigned_agent=self.agent)
        self.make_inquiry(assigned_agent=self.agent2)
        self.make_inquiry(department=self.department)

    def test_agent_workload_groups_and_orders(self):
        self.auth(self.manager)
        data = self.client.get(WORKLOAD_URL).json()
        # The unassigned inquiry is excluded from per-agent rows.
        self.assertEqual(data["count"], 2)
        rows = {row["email"]: row for row in data["results"]}
        self.assertEqual(rows["agent@acme.test"]["total"], 3)
        self.assertEqual(rows["agent2@acme.test"]["total"], 1)
        # Ordered busiest first.
        self.assertEqual(data["results"][0]["email"], "agent@acme.test")

    def test_department_performance_groups(self):
        self.auth(self.manager)
        data = self.client.get(DEPARTMENTS_URL).json()
        self.assertEqual(data["count"], 1)
        row = data["results"][0]
        self.assertEqual(row["department"], "Support")
        self.assertEqual(row["total"], 1)

    def test_plain_agent_is_forbidden_from_workload_reports(self):
        self.auth(self.agent)
        self.assertEqual(self.client.get(WORKLOAD_URL).status_code, 403)
        self.assertEqual(self.client.get(DEPARTMENTS_URL).status_code, 403)
        # …but may still read the overview, scoped to their own work.
        overview = self.client.get(OVERVIEW_URL).json()
        self.assertEqual(overview["total"], 3)

    def test_team_leader_can_read_workload_reports(self):
        self.auth(self.leader)
        self.assertEqual(self.client.get(WORKLOAD_URL).status_code, 200)
        self.assertEqual(self.client.get(DEPARTMENTS_URL).status_code, 200)


# ---------------------------------------------------------------------------
# SLA report endpoint
# ---------------------------------------------------------------------------
class SLAReportEndpointTests(ReportTestCase):
    def test_sla_report_shape(self):
        self.auth(self.manager)
        breached = self.make_inquiry()
        self.breach_instance(breached)
        healthy = self.make_inquiry()
        instance = sla_services.start_sla(healthy, policy=self.policy)
        instance.status = SLAInstanceStatus.MET
        instance.save()

        data = self.client.get(SLA_URL).json()
        self.assertEqual(data["total_instances"], 2)
        self.assertEqual(data["breached"], 1)
        self.assertEqual(data["met"], 1)
        self.assertEqual(data["compliance_percent"], 50.0)
        self.assertIn("first_response_met_percent", data)
        self.assertIn("resolution_met_percent", data)


# ---------------------------------------------------------------------------
# Exports
# ---------------------------------------------------------------------------
class ReportExportTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.manager)
        self.make_inquiry(subject="Export me", department=self.department)

    def test_csv_export(self):
        response = self.client.get(f"{INQUIRIES_URL}?export=csv")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn("attachment", response["Content-Disposition"])
        body = response.content.decode()
        self.assertIn("Ticket,Subject,Status", body)
        self.assertIn("Export me", body)

    def test_xlsx_export_is_a_valid_workbook(self):
        response = self.client.get(f"{INQUIRIES_URL}?export=xlsx")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response["Content-Type"].endswith("spreadsheetml.sheet")
        )
        with zipfile.ZipFile(BytesIO(response.content)) as zf:
            names = set(zf.namelist())
            self.assertIn("xl/worksheets/sheet1.xml", names)
            sheet = zf.read("xl/worksheets/sheet1.xml").decode()
            self.assertIn("Export me", sheet)

    def test_workload_and_department_exports(self):
        self.make_inquiry(assigned_agent=self.agent)
        csv_resp = self.client.get(f"{WORKLOAD_URL}?export=csv")
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("agent@acme.test", csv_resp.content.decode())

        dept_resp = self.client.get(f"{DEPARTMENTS_URL}?export=xlsx")
        self.assertEqual(dept_resp.status_code, 200)
        self.assertTrue(dept_resp.content.startswith(b"PK"))

    def test_export_honours_filters(self):
        self.make_inquiry(subject="Filtered out", status=InquiryStatus.CLOSED)
        body = self.client.get(
            f"{INQUIRIES_URL}?export=csv&status=new"
        ).content.decode()
        self.assertNotIn("Filtered out", body)

    def test_unknown_export_format_is_a_400(self):
        response = self.client.get(f"{INQUIRIES_URL}?export=pdf")
        self.assertEqual(response.status_code, 400)


# ---------------------------------------------------------------------------
# Pagination, access control & isolation
# ---------------------------------------------------------------------------
class ReportAccessTests(ReportTestCase):
    def test_unauthenticated_is_401(self):
        self.assertEqual(self.client.get(OVERVIEW_URL).status_code, 401)

    def test_customer_is_forbidden_everywhere(self):
        self.auth(self.customer_user)
        for url in (
            OVERVIEW_URL,
            INQUIRIES_URL,
            WORKLOAD_URL,
            DEPARTMENTS_URL,
            SLA_URL,
        ):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_member_without_membership_is_forbidden(self):
        stranger = self.make_user("stranger@x.test", [RoleCode.MANAGER])
        self.auth(stranger)
        self.assertEqual(self.client.get(OVERVIEW_URL).status_code, 403)

    def test_agent_filter_cannot_escape_self_for_plain_agents(self):
        self.make_inquiry(assigned_agent=self.agent)
        self.make_inquiry(assigned_agent=self.agent2)
        self.auth(self.agent)
        # Requesting another agent's id is silently narrowed to self.
        data = self.client.get(
            f"{INQUIRIES_URL}?agent={self.agent2.pk}"
        ).json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["agent"], "agent@acme.test")

    def test_reports_are_tenant_isolated(self):
        self.make_inquiry(tenant=self.globex, subject="foreign")
        self.auth(self.globex_manager)
        data = self.client.get(INQUIRIES_URL).json()
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["subject"], "foreign")

        self.auth(self.manager)
        data = self.client.get(INQUIRIES_URL).json()
        subjects = [row["subject"] for row in data["results"]]
        self.assertNotIn("foreign", subjects)

    def test_inquiries_endpoint_paginates(self):
        self.auth(self.manager)
        for i in range(30):
            self.make_inquiry(subject=f"bulk-{i}")
        data = self.client.get(INQUIRIES_URL).json()
        self.assertEqual(data["count"], 30)
        self.assertEqual(len(data["results"]), 25)
        self.assertIsNotNone(data["next"])
