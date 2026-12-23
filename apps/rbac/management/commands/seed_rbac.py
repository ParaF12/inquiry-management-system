"""Seed the five built-in platform roles.

Idempotent: safe to run repeatedly (e.g. after deploy or in CI).

    python manage.py seed_rbac
"""

from django.core.management.base import BaseCommand

from apps.rbac.services import seed_system_roles


class Command(BaseCommand):
    help = "Create/refresh the built-in RBAC system roles."

    def handle(self, *args, **options):
        roles = seed_system_roles()
        for role in roles:
            self.stdout.write(
                self.style.SUCCESS(f"  ✓ {role.code}: {role.name}")
            )
        self.stdout.write(
            self.style.SUCCESS(f"Seeded {len(roles)} system role(s).")
        )
