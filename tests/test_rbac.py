"""RBAC tests: role/permission management, role↔permission mapping, user
activation and the reusable permission classes.
"""

from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.rbac.models import Role, RoleCode
from apps.rbac.permissions import HasPermissionCode, HasRole, IsManagerOrAdmin
from apps.tenants.selectors import effective_tenant_role_codes
from tests.test_tenants import TenantTestCase

User = get_user_model()
PASSWORD = "Str0ng!Passw0rd"

ROLES_URL = "/api/v1/roles/"
PERMISSIONS_URL = "/api/v1/permissions/"
USERS_URL = "/api/v1/users/"
LOGIN_URL = "/api/v1/auth/token/"


class RBACTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def make_user(self, email, role_codes=(), **kwargs):
        user = User.objects.create_user(email=email, password=PASSWORD, **kwargs)
        if role_codes:
            user.roles.set(Role.objects.filter(code__in=list(role_codes)))
        return user

    def auth(self, user):
        self.client.force_authenticate(user)


class SystemRoleTests(RBACTestCase):
    def test_five_system_roles_are_seeded(self):
        codes = set(
            Role.objects.filter(is_system=True).values_list("code", flat=True)
        )
        self.assertEqual(codes, {c.value for c in RoleCode})


class RoleEndpointAuthorizationTests(RBACTestCase):
    def test_list_roles_requires_authentication(self):
        self.assertEqual(self.client.get(ROLES_URL).status_code, 401)

    def test_customer_forbidden_from_role_management(self):
        self.auth(self.make_user("c@example.com", [RoleCode.CUSTOMER]))
        self.assertEqual(self.client.get(ROLES_URL).status_code, 403)

    def test_manager_can_list_roles(self):
        self.auth(self.make_user("m@example.com", [RoleCode.MANAGER]))
        response = self.client.get(ROLES_URL)
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.json()["count"], 5)


class RoleManagementTests(RBACTestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.make_user("admin@example.com", [RoleCode.SYSTEM_ADMIN]))

    def test_create_and_delete_custom_role(self):
        response = self.client.post(
            ROLES_URL,
            {"code": "auditor", "name": "Auditor"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        role_id = response.json()["id"]
        delete = self.client.delete(f"{ROLES_URL}{role_id}/")
        self.assertEqual(delete.status_code, 204)

    def test_system_role_cannot_be_deleted(self):
        role = Role.objects.get(code=RoleCode.MANAGER)
        response = self.client.delete(f"{ROLES_URL}{role.id}/")
        self.assertEqual(response.status_code, 400)

    def test_role_permission_mapping(self):
        role = Role.objects.get(code=RoleCode.SUPPORT_AGENT)
        perms = list(Permission.objects.filter(content_type__app_label="rbac")[:2])
        response = self.client.post(
            f"{ROLES_URL}{role.id}/permissions/",
            {"permissions": [p.id for p in perms]},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            set(response.json()["permission_codes"]),
            {f"rbac.{p.codename}" for p in perms},
        )


class PermissionCatalogueTests(RBACTestCase):
    def test_manager_can_read_permission_catalogue(self):
        self.auth(self.make_user("m@example.com", [RoleCode.MANAGER]))
        response = self.client.get(PERMISSIONS_URL)
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(response.json()["count"], 1)


class UserManagementTests(TenantTestCase):
    """``/users/`` is tenant-scoped: members of the resolved tenant only."""

    def setUp(self):
        super().setUp()
        self.tenant = self.make_tenant("acme")
        self.globex = self.make_tenant("globex")
        self.manager = self.make_user("manager@example.com", [RoleCode.MANAGER])
        self.add_member(
            self.tenant,
            self.manager,
            role_codes=[RoleCode.MANAGER],
            is_default=True,
        )
        self.target = self.make_user("target@example.com", [RoleCode.CUSTOMER])
        self.add_member(
            self.tenant, self.target, role_codes=[RoleCode.CUSTOMER]
        )
        self.auth(self.manager)

    def test_deactivate_and_activate_user(self):
        deactivate = self.client.post(f"{USERS_URL}{self.target.id}/deactivate/")
        self.assertEqual(deactivate.status_code, 200, deactivate.content)
        self.target.refresh_from_db()
        self.assertFalse(self.target.is_active)

        # A deactivated user can no longer authenticate.
        self.client.force_authenticate(None)
        login = self.client.post(
            LOGIN_URL,
            {"email": "target@example.com", "password": PASSWORD},
            format="json",
        )
        self.assertEqual(login.status_code, 401)

        self.auth(self.manager)
        reactivate = self.client.post(f"{USERS_URL}{self.target.id}/activate/")
        self.assertEqual(reactivate.status_code, 200)
        self.target.refresh_from_db()
        self.assertTrue(self.target.is_active)

    def test_cannot_deactivate_self(self):
        response = self.client.post(f"{USERS_URL}{self.manager.id}/deactivate/")
        self.assertEqual(response.status_code, 400)

    def test_assign_roles_by_code(self):
        response = self.client.post(
            f"{USERS_URL}{self.target.id}/roles/",
            {"roles": [RoleCode.SUPPORT_AGENT]},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.target.refresh_from_db()
        # Roles are written to the tenant membership (platform roles keep only
        # the global SYSTEM_ADMIN grant).
        self.assertEqual(
            effective_tenant_role_codes(self.target, self.tenant),
            {RoleCode.SUPPORT_AGENT},
        )

    def test_assign_unknown_role_rejected(self):
        response = self.client.post(
            f"{USERS_URL}{self.target.id}/roles/",
            {"roles": ["ghost"]},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_customer_cannot_list_users(self):
        customer = self.make_user("c2@example.com", [RoleCode.CUSTOMER])
        self.add_member(
            self.tenant, customer, role_codes=[RoleCode.CUSTOMER]
        )
        self.auth(customer)
        self.assertEqual(self.client.get(USERS_URL).status_code, 403)

    def test_foreign_tenant_users_are_invisible_and_unactionable(self):
        outsider = self.make_user("outsider@example.com", [RoleCode.CUSTOMER])
        self.add_member(
            self.globex, outsider, role_codes=[RoleCode.CUSTOMER]
        )
        listing = self.client.get(USERS_URL).json()
        emails = [row["email"] for row in listing["results"]]
        self.assertIn("target@example.com", emails)
        self.assertNotIn("outsider@example.com", emails)
        # Object-level actions against a foreign user are 404, not 403.
        response = self.client.post(
            f"{USERS_URL}{outsider.id}/deactivate/"
        )
        self.assertEqual(response.status_code, 404)


class PermissionClassTests(RBACTestCase):
    """Unit tests for the reusable permission classes."""

    def setUp(self):
        super().setUp()
        self.manager = self.make_user("m2@example.com", [RoleCode.MANAGER])
        self.customer = self.make_user("c3@example.com", [RoleCode.CUSTOMER])
        self.anonymous = AnonymousUser()

    @staticmethod
    def _request(user):
        return SimpleNamespace(user=user)

    def test_has_role_factory(self):
        permission = HasRole(RoleCode.MANAGER)()
        self.assertTrue(
            permission.has_permission(self._request(self.manager), None)
        )
        self.assertFalse(
            permission.has_permission(self._request(self.customer), None)
        )

    def test_anonymous_denied(self):
        self.assertFalse(
            IsManagerOrAdmin().has_permission(
                self._request(self.anonymous), None
            )
        )

    def test_inactive_user_denied(self):
        self.manager.is_active = False
        self.assertFalse(
            IsManagerOrAdmin().has_permission(
                self._request(self.manager), None
            )
        )

    def test_superuser_bypasses_role_checks(self):
        superuser = User.objects.create_superuser(
            email="root@example.com", password=PASSWORD
        )
        self.assertTrue(
            IsManagerOrAdmin().has_permission(
                self._request(superuser), None
            )
        )

    def test_permission_code_enforced_via_role(self):
        permission = Permission.objects.get(
            content_type__app_label="rbac", codename="add_role"
        )
        Role.objects.get(code=RoleCode.MANAGER).permissions.add(permission)
        view = SimpleNamespace(required_permission="rbac.add_role")
        self.assertTrue(
            HasPermissionCode().has_permission(self._request(self.manager), view)
        )
        self.assertFalse(
            HasPermissionCode().has_permission(self._request(self.customer), view)
        )
