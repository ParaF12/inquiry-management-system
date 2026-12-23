"""Seed sample development tenants, members and a platform administrator.

Idempotent: safe to run repeatedly.

    python manage.py seed_tenants

Creates two demo tenants (with departments, a manager and an agent each) plus a
platform System Administrator, so tenant resolution and isolation can be
exercised locally.
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.rbac.models import RoleCode
from apps.rbac.services import seed_system_roles
from apps.tenants.models import (
    Department,
    MembershipStatus,
    Tenant,
    TenantStatus,
)

User = get_user_model()

DEMO_PASSWORD = "Str0ng!Passw0rd"

TENANT_SPECS = (
    {
        "slug": "acme",
        "name": "Acme Corporation",
        "plan": "enterprise",
        "status": TenantStatus.ACTIVE,
        "settings": {
            "locale": "en",
            "branding": {
                "display_name": "Acme Support",
                "primary_color": "#D71921",
            },
            "sla": {"default_first_response_minutes": 30},
        },
        "departments": (("Support", "support"), ("Sales", "sales")),
        "members": (
            {
                "email": "acme.manager@example.com",
                "full_name": "Acme Manager",
                "roles": (RoleCode.MANAGER,),
                "department": "support",
                "is_default": True,
            },
            {
                "email": "acme.agent@example.com",
                "full_name": "Acme Agent",
                "roles": (RoleCode.SUPPORT_AGENT,),
                "department": "support",
            },
        ),
    },
    {
        "slug": "globex",
        "name": "Globex Industries",
        "plan": "standard",
        "status": TenantStatus.ACTIVE,
        "settings": {
            "locale": "en",
            "branding": {"display_name": "Globex Helpdesk"},
        },
        "departments": (("Helpdesk", "helpdesk"),),
        "members": (
            {
                "email": "globex.manager@example.com",
                "full_name": "Globex Manager",
                "roles": (RoleCode.MANAGER,),
                "department": "helpdesk",
                "is_default": True,
            },
            {
                "email": "globex.agent@example.com",
                "full_name": "Globex Agent",
                "roles": (RoleCode.SUPPORT_AGENT,),
                "department": "helpdesk",
            },
        ),
    },
)

PLATFORM_ADMIN = {
    "email": "root@example.com",
    "full_name": "Platform Administrator",
    "roles": (RoleCode.SYSTEM_ADMIN,),
}


class Command(BaseCommand):
    help = "Create sample development tenants, members and a platform admin."

    def handle(self, *args, **options):
        seed_system_roles()

        for spec in TENANT_SPECS:
            self._seed_tenant(spec)
        self._seed_platform_admin()

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(TENANT_SPECS)} sample tenant(s) and a platform admin."
            )
        )
        self.stdout.write(
            self.style.WARNING(
                f"Demo accounts use the password: {DEMO_PASSWORD}"
            )
        )

    # ------------------------------------------------------------------
    def _seed_tenant(self, spec):
        tenant, _ = Tenant.objects.update_or_create(
            slug=spec["slug"],
            defaults={
                "name": spec["name"],
                "plan": spec["plan"],
                "status": spec["status"],
                "settings": spec["settings"],
            },
        )

        departments = {}
        for name, code in spec["departments"]:
            department, _ = Department.all_objects.update_or_create(
                tenant=tenant,
                code=code,
                deleted_at__isnull=True,
                defaults={"name": name, "is_active": True},
            )
            departments[code] = department

        for member in spec["members"]:
            self._seed_membership(tenant, departments, member)

        self.stdout.write(
            self.style.SUCCESS(f"  ✓ tenant '{tenant.slug}' ({tenant.name})")
        )

    def _seed_membership(self, tenant, departments, member):
        user = self._get_or_create_user(member["email"], member["full_name"])
        user.roles.set(self._roles_for(member["roles"]))

        from apps.tenants.services import add_membership

        with transaction.atomic():
            add_membership(
                tenant=tenant,
                user=user,
                role_codes=list(member["roles"]),
                department=departments.get(member.get("department")),
                status=MembershipStatus.ACTIVE,
                is_default=member.get("is_default", False),
            )
        self.stdout.write(f"      · {member['email']} ({', '.join(member['roles'])})")

    def _seed_platform_admin(self):
        from apps.rbac.selectors import get_role_by_code

        user = self._get_or_create_user(
            PLATFORM_ADMIN["email"], PLATFORM_ADMIN["full_name"]
        )
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=["is_staff", "is_superuser", "updated_at"])
        role = get_role_by_code(RoleCode.SYSTEM_ADMIN)
        if role is not None:
            user.roles.add(role)
        self.stdout.write(
            self.style.SUCCESS(f"  ✓ platform admin '{PLATFORM_ADMIN['email']}'")
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _roles_for(codes):
        from apps.rbac.selectors import roles_for_codes

        return roles_for_codes(codes)

    @staticmethod
    def _get_or_create_user(email, full_name):
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            user = User.objects.create_user(
                email=email, password=DEMO_PASSWORD, full_name=full_name
            )
        elif full_name and user.full_name != full_name:
            user.full_name = full_name
            user.save(update_fields=["full_name", "updated_at"])
        return user
