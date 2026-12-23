"""Phase 4 — multi-tenant architecture tests.

Covers the security-critical property of this phase: a caller can only ever
reach data inside a tenant they belong to. Tenant context is always resolved
from the authenticated identity; a client-supplied tenant id may only *select*
among the caller's own memberships and can never grant access.

Also covers tenant configuration, the tenant-aware default manager, database
constraints, and the PostgreSQL Row-Level Security evaluation hook.
"""

import importlib
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from apps.customers.models import Company, Customer
from apps.rbac.models import Role, RoleCode
from apps.tenants import services
from apps.tenants.context import (
    TenantAccessDenied,
    clear_current_tenant,
    set_current_tenant,
)
from apps.tenants.db import rls_enabled, set_db_tenant
from apps.tenants.models import (
    Department,
    Membership,
    MembershipStatus,
    Tenant,
    TenantStatus,
)
from apps.tenants.selectors import effective_tenant_role_codes
from apps.tenants.services import resolve_tenant_for_user

User = get_user_model()
PASSWORD = "Str0ng!Passw0rd"

TENANTS_URL = "/api/v1/tenants/"
DEPARTMENTS_URL = "/api/v1/departments/"
MEMBERSHIPS_URL = "/api/v1/memberships/"
CUSTOMERS_URL = "/api/v1/customers/"
COMPANIES_URL = "/api/v1/companies/"


class TenantTestCase(TestCase):
    """Shared fixtures/helpers for the tenancy tests."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        # Context vars are thread-local, not transaction-scoped: always clean up.
        self.addCleanup(clear_current_tenant)

    def make_tenant(self, slug, name=None, **kwargs):
        kwargs.setdefault("status", TenantStatus.ACTIVE)
        return services.create_tenant(name=name or slug.title(), slug=slug, **kwargs)

    def make_user(self, email, role_codes=(), **kwargs):
        user = User.objects.create_user(email=email, password=PASSWORD, **kwargs)
        if role_codes:
            user.roles.set(Role.objects.filter(code__in=list(role_codes)))
        return user

    def add_member(self, tenant, user, role_codes=(), department=None, is_default=True):
        return services.add_membership(
            tenant=tenant,
            user=user,
            role_codes=list(role_codes),
            department=department,
            is_default=is_default,
        )

    def auth(self, user):
        self.client.force_authenticate(user)


# ---------------------------------------------------------------------------
# Tenant model, configuration and database constraints
# ---------------------------------------------------------------------------
class TenantModelTests(TenantTestCase):
    def test_active_slug_is_unique(self):
        self.make_tenant("acme")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Tenant.objects.create(name="Dup", slug="acme")

    def test_slug_can_be_reused_after_soft_delete(self):
        tenant = self.make_tenant("acme")
        tenant.delete()  # soft delete
        # A new live tenant may reclaim the slug.
        self.make_tenant("acme", name="Acme Again")
        self.assertEqual(Tenant.objects.alive().filter(slug="acme").count(), 1)

    def test_effective_config_merges_defaults_and_overrides(self):
        tenant = self.make_tenant(
            "acme", settings={"branding": {"primary_color": "#D71921"}}
        )
        config = tenant.config
        self.assertEqual(config["branding"]["primary_color"], "#D71921")
        # Untouched defaults survive the merge.
        self.assertEqual(config["branding"]["logo_url"], "")
        self.assertEqual(config["sla"]["default_first_response_minutes"], 60)

    def test_update_settings_deep_merges_and_persists(self):
        tenant = self.make_tenant(
            "acme", settings={"branding": {"primary_color": "#000000"}}
        )
        services.update_tenant_settings(
            tenant, {"branding": {"logo_url": "https://cdn/acme.png"}}
        )
        tenant.refresh_from_db()
        self.assertEqual(tenant.settings["branding"]["primary_color"], "#000000")
        self.assertEqual(tenant.settings["branding"]["logo_url"], "https://cdn/acme.png")

    def test_tenant_config_is_isolated_between_tenants(self):
        acme = self.make_tenant("acme", settings={"locale": "en"})
        globex = self.make_tenant("globex", settings={"locale": "fr"})
        services.update_tenant_settings(acme, {"branding": {"display_name": "Acme"}})
        globex.refresh_from_db()
        self.assertNotIn("display_name", globex.settings.get("branding", {}))


class TenantConstraintTests(TenantTestCase):
    def test_membership_unique_per_tenant_and_user(self):
        tenant = self.make_tenant("acme")
        user = self.make_user("m@example.com")
        self.add_member(tenant, user)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Membership.all_objects.create(tenant=tenant, user=user)

    def test_company_name_unique_per_tenant(self):
        acme = self.make_tenant("acme")
        globex = self.make_tenant("globex")
        Company.all_objects.create(tenant=acme, name="Initech")
        Company.all_objects.create(tenant=globex, name="Initech")  # other tenant OK
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Company.all_objects.create(tenant=acme, name="Initech")

    def test_customer_email_unique_per_tenant_but_shared_across_tenants(self):
        acme = self.make_tenant("acme")
        globex = self.make_tenant("globex")
        Customer.all_objects.create(tenant=acme, name="A", email="shared@example.com")
        # Same email is fine in a different tenant.
        Customer.all_objects.create(tenant=globex, name="B", email="shared@example.com")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Customer.all_objects.create(
                    tenant=acme, name="C", email="shared@example.com"
                )

    def test_department_code_unique_per_tenant(self):
        acme = self.make_tenant("acme")
        globex = self.make_tenant("globex")
        services.create_department(tenant=acme, name="Support", code="support")
        services.create_department(tenant=globex, name="Support", code="support")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Department.all_objects.create(tenant=acme, name="Other", code="support")


# ---------------------------------------------------------------------------
# Tenant context resolution (never trust request-supplied tenant ids)
# ---------------------------------------------------------------------------
class TenantResolutionTests(TenantTestCase):
    def test_no_reference_returns_default_membership_tenant(self):
        acme = self.make_tenant("acme")
        globex = self.make_tenant("globex")
        user = self.make_user("m@example.com")
        self.add_member(globex, user, is_default=False)
        self.add_member(acme, user, is_default=True)
        self.assertEqual(resolve_tenant_for_user(user).pk, acme.pk)

    def test_reference_selects_among_own_memberships(self):
        acme = self.make_tenant("acme")
        globex = self.make_tenant("globex")
        user = self.make_user("m@example.com")
        self.add_member(acme, user, is_default=True)
        self.add_member(globex, user, is_default=False)
        self.assertEqual(resolve_tenant_for_user(user, "globex").pk, globex.pk)
        self.assertEqual(
            resolve_tenant_for_user(user, str(globex.id)).pk, globex.pk
        )

    def test_reference_to_non_member_tenant_is_denied(self):
        acme = self.make_tenant("acme")
        self.make_tenant("globex")
        user = self.make_user("m@example.com")
        self.add_member(acme, user, is_default=True)
        with self.assertRaises(TenantAccessDenied):
            resolve_tenant_for_user(user, "globex")

    def test_unknown_reference_is_denied(self):
        user = self.make_user("m@example.com")
        with self.assertRaises(TenantAccessDenied):
            resolve_tenant_for_user(user, "does-not-exist")

    def test_superuser_may_target_any_existing_tenant(self):
        acme = self.make_tenant("acme")
        root = User.objects.create_superuser(
            email="root@example.com", password=PASSWORD
        )
        self.assertEqual(resolve_tenant_for_user(root, "acme").pk, acme.pk)

    def test_unauthenticated_returns_none(self):
        self.assertIsNone(resolve_tenant_for_user(None))
        self.assertIsNone(resolve_tenant_for_user(AnonymousUser()))

    def test_only_active_memberships_resolve(self):
        acme = self.make_tenant("acme")
        user = self.make_user("m@example.com")
        membership = self.add_member(acme, user, is_default=True)
        services.set_membership_status(membership, status=MembershipStatus.DISABLED)
        self.assertIsNone(resolve_tenant_for_user(user))
        with self.assertRaises(TenantAccessDenied):
            resolve_tenant_for_user(user, "acme")

    def test_effective_roles_combine_platform_and_tenant_roles(self):
        acme = self.make_tenant("acme")
        user = self.make_user("m@example.com", [RoleCode.MANAGER])
        self.add_member(acme, user, role_codes=[RoleCode.SUPPORT_AGENT])
        codes = effective_tenant_role_codes(user, acme)
        self.assertEqual(codes, {RoleCode.MANAGER, RoleCode.SUPPORT_AGENT})


# ---------------------------------------------------------------------------
# Tenant-aware default manager
# ---------------------------------------------------------------------------
class TenantManagerScopingTests(TenantTestCase):
    def test_default_manager_scopes_to_current_tenant(self):
        acme = self.make_tenant("acme")
        globex = self.make_tenant("globex")
        Customer.all_objects.create(tenant=acme, name="Acme Customer")
        globex_customer = Customer.all_objects.create(
            tenant=globex, name="Globex Customer"
        )

        # Unscoped escape hatch sees both tenants.
        self.assertEqual(Customer.all_objects.count(), 2)

        token = set_current_tenant(acme)
        self.addCleanup(clear_current_tenant, token)

        # Default manager sees only the bound tenant.
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(Customer.objects.first().tenant_id, acme.id)
        # Foreign rows are invisible even by explicit primary key.
        self.assertEqual(Customer.objects.filter(pk=globex_customer.pk).count(), 0)

    def test_model_save_defaults_tenant_from_context(self):
        acme = self.make_tenant("acme")
        token = set_current_tenant(acme)
        self.addCleanup(clear_current_tenant, token)
        customer = Customer(name="Context Stamped")
        customer.save()
        self.assertEqual(customer.tenant_id, acme.id)


# ---------------------------------------------------------------------------
# Cross-tenant access attempts over the API
# ---------------------------------------------------------------------------
class CrossTenantAccessTests(TenantTestCase):
    def setUp(self):
        super().setUp()
        self.acme = self.make_tenant("acme", name="Acme")
        self.globex = self.make_tenant("globex", name="Globex")

        self.acme_dept = services.create_department(
            tenant=self.acme, name="Support", code="support"
        )
        self.globex_dept = services.create_department(
            tenant=self.globex, name="Helpdesk", code="helpdesk"
        )

        self.manager = self.make_user("acme.manager@example.com", [RoleCode.MANAGER])
        self.add_member(
            self.acme,
            self.manager,
            role_codes=[RoleCode.MANAGER],
            department=self.acme_dept,
            is_default=True,
        )

        self.acme_customer = Customer.all_objects.create(
            tenant=self.acme, name="Acme Customer", email="c@acme.test"
        )
        self.globex_customer = Customer.all_objects.create(
            tenant=self.globex, name="Globex Customer", email="c@globex.test"
        )
        self.auth(self.manager)

    def test_foreign_tenant_header_is_rejected(self):
        response = self.client.get(
            CUSTOMERS_URL, HTTP_X_TENANT_ID=str(self.globex.id)
        )
        self.assertEqual(response.status_code, 403)

    def test_foreign_tenant_query_param_is_rejected(self):
        response = self.client.get(f"{CUSTOMERS_URL}?tenant=globex")
        self.assertEqual(response.status_code, 403)

    def test_malformed_tenant_header_is_rejected_cleanly(self):
        # A garbage reference from an untrusted client must deny, not 500.
        response = self.client.get(CUSTOMERS_URL, HTTP_X_TENANT_ID="not-a-uuid")
        self.assertEqual(response.status_code, 403)

    def test_listing_returns_only_bound_tenant_records(self):
        response = self.client.get(CUSTOMERS_URL)
        self.assertEqual(response.status_code, 200)
        names = [row["name"] for row in response.json()["results"]]
        self.assertEqual(names, ["Acme Customer"])

    def test_foreign_customer_detail_returns_404(self):
        response = self.client.get(f"{CUSTOMERS_URL}{self.globex_customer.id}/")
        self.assertEqual(response.status_code, 404)

    def test_foreign_department_detail_returns_404(self):
        response = self.client.get(f"{DEPARTMENTS_URL}{self.globex_dept.id}/")
        self.assertEqual(response.status_code, 404)

    def test_created_records_are_stamped_with_bound_tenant(self):
        response = self.client.post(
            CUSTOMERS_URL,
            {"name": "New Acme Customer", "email": "new@acme.test"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        created = Customer.all_objects.get(pk=response.json()["id"])
        self.assertEqual(created.tenant_id, self.acme.id)

    def test_customer_cannot_reference_foreign_company(self):
        globex_company = Company.all_objects.create(
            tenant=self.globex, name="Globex Co"
        )
        response = self.client.post(
            CUSTOMERS_URL,
            {"name": "Bad", "company": str(globex_company.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_department_cannot_reference_foreign_parent(self):
        response = self.client.post(
            DEPARTMENTS_URL,
            {"name": "Child", "code": "child", "parent": str(self.globex_dept.id)},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_membership_listing_is_tenant_scoped(self):
        response = self.client.get(MEMBERSHIPS_URL)
        self.assertEqual(response.status_code, 200)
        emails = [row["user"]["email"] for row in response.json()["results"]]
        self.assertEqual(emails, ["acme.manager@example.com"])

    def test_membership_create_stays_within_bound_tenant(self):
        newcomer = self.make_user("newcomer@example.com")
        response = self.client.post(
            MEMBERSHIPS_URL,
            {
                "user_email": "newcomer@example.com",
                "roles": [RoleCode.SUPPORT_AGENT],
                "department": str(self.acme_dept.id),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        membership = Membership.all_objects.get(user=newcomer)
        self.assertEqual(membership.tenant_id, self.acme.id)

    def test_membership_cannot_reference_foreign_department(self):
        self.make_user("newcomer2@example.com")
        response = self.client.post(
            MEMBERSHIPS_URL,
            {
                "user_email": "newcomer2@example.com",
                "department": str(self.globex_dept.id),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_duplicate_membership_is_rejected(self):
        response = self.client.post(
            MEMBERSHIPS_URL,
            {"user_email": "acme.manager@example.com"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_member_of_two_tenants_may_switch_with_header(self):
        self.add_member(
            self.globex,
            self.manager,
            role_codes=[RoleCode.SUPPORT_AGENT],
            department=self.globex_dept,
            is_default=False,
        )
        response = self.client.get(CUSTOMERS_URL, HTTP_X_TENANT_ID="globex")
        self.assertEqual(response.status_code, 200)
        names = [row["name"] for row in response.json()["results"]]
        self.assertEqual(names, ["Globex Customer"])

    def test_member_cannot_read_foreign_tenant_config(self):
        response = self.client.get(f"{TENANTS_URL}{self.globex.id}/config/")
        self.assertEqual(response.status_code, 404)

    def test_member_can_read_own_tenant_config(self):
        response = self.client.get(f"{TENANTS_URL}{self.acme.id}/config/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["slug"], "acme")

    def test_member_cannot_patch_tenant_config(self):
        response = self.client.patch(
            f"{TENANTS_URL}{self.acme.id}/config/",
            {"settings": {"locale": "fr"}},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_current_endpoint_returns_bound_tenant(self):
        response = self.client.get(f"{TENANTS_URL}current/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["slug"], "acme")


# ---------------------------------------------------------------------------
# Tenant-aware permissions
# ---------------------------------------------------------------------------
class TenantPermissionTests(TenantTestCase):
    def setUp(self):
        super().setUp()
        self.acme = self.make_tenant("acme")
        self.customer_user = self.make_user("customer@example.com", [RoleCode.CUSTOMER])
        self.add_member(
            self.acme,
            self.customer_user,
            role_codes=[RoleCode.CUSTOMER],
            is_default=True,
        )
        self.auth(self.customer_user)

    def test_authenticated_user_without_membership_is_forbidden(self):
        stranger = self.make_user("stranger@example.com", [RoleCode.CUSTOMER])
        self.auth(stranger)
        self.assertEqual(self.client.get(CUSTOMERS_URL).status_code, 403)

    def test_customer_may_read_customers(self):
        self.assertEqual(self.client.get(CUSTOMERS_URL).status_code, 200)

    def test_customer_may_not_create_customer(self):
        response = self.client.post(CUSTOMERS_URL, {"name": "X"}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_customer_may_not_manage_departments(self):
        response = self.client.post(
            DEPARTMENTS_URL, {"name": "X", "code": "x"}, format="json"
        )
        self.assertEqual(response.status_code, 403)


# ---------------------------------------------------------------------------
# Platform administration of tenants
# ---------------------------------------------------------------------------
class TenantAdminApiTests(TenantTestCase):
    def setUp(self):
        super().setUp()
        self.root = User.objects.create_superuser(
            email="root@example.com", password=PASSWORD
        )
        self.auth(self.root)

    def test_superuser_can_create_tenant(self):
        response = self.client.post(
            TENANTS_URL, {"name": "Initech", "slug": "initech"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_non_admin_cannot_list_tenants(self):
        self.auth(self.make_user("m@example.com", [RoleCode.MANAGER]))
        self.assertEqual(self.client.get(TENANTS_URL).status_code, 403)

    def test_superuser_can_patch_tenant_config(self):
        tenant = self.make_tenant("acme")
        response = self.client.patch(
            f"{TENANTS_URL}{tenant.id}/config/",
            {"settings": {"branding": {"display_name": "Acme Support"}}},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        tenant.refresh_from_db()
        self.assertEqual(tenant.settings["branding"]["display_name"], "Acme Support")


# ---------------------------------------------------------------------------
# PostgreSQL Row-Level Security evaluation
# ---------------------------------------------------------------------------
class TenantRlsEvaluationTests(TenantTestCase):
    def test_rls_is_inactive_on_non_postgres_backend(self):
        # SQLite cannot enforce RLS, so application-level scoping is the guard;
        # RLS is only engaged on PostgreSQL (see docs/tenant-isolation.md).
        self.assertFalse(rls_enabled())

    def test_set_db_tenant_is_a_safe_noop_without_rls(self):
        tenant = self.make_tenant("acme")
        set_db_tenant(tenant.pk)  # must not raise on SQLite
        set_db_tenant(None)

    def test_rls_migration_targets_every_tenant_table(self):
        module = importlib.import_module(
            "apps.tenants.migrations.0002_row_level_security"
        )
        for table in (
            "tenants_department",
            "tenants_membership",
            "customers_company",
            "customers_customer",
        ):
            self.assertIn(table, module.TENANT_TABLES)
        # The policy predicate is keyed on the per-session tenant setting.
        self.assertIn("app.current_tenant", module._PREDICATE)

    def test_rls_migration_is_noop_off_postgres(self):
        module = importlib.import_module(
            "apps.tenants.migrations.0002_row_level_security"
        )
        fake_editor = SimpleNamespace(connection=connection)
        self.assertIsNone(module.enable_rls(None, fake_editor))
        self.assertIsNone(module.disable_rls(None, fake_editor))
