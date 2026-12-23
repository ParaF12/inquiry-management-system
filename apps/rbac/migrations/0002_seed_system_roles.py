"""Seed the five built-in platform roles.

Creates the system roles idempotently so they exist after ``migrate`` in every
environment (including the CI/test database). Permission mapping is intentionally
left to ``manage.py seed_rbac`` / the RBAC API because Django permissions are
created by the ``post_migrate`` signal, i.e. after migrations run.
"""

from django.db import migrations

SYSTEM_ROLES = (
    ("customer", "Customer", "End user who raises and tracks own inquiries."),
    ("support_agent", "Support Agent", "Handles assigned tickets."),
    ("team_leader", "Team Leader", "Owns a team's queue and its reports."),
    (
        "manager",
        "Manager",
        "Full tenant oversight of tickets, users, SLA and reports.",
    ),
    (
        "system_admin",
        "System Administrator",
        "Platform-wide administration across tenants.",
    ),
)


def seed_roles(apps, schema_editor):
    Role = apps.get_model("rbac", "Role")
    for code, name, description in SYSTEM_ROLES:
        Role.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "description": description,
                "is_system": True,
            },
        )


def unseed_roles(apps, schema_editor):
    Role = apps.get_model("rbac", "Role")
    Role.objects.filter(code__in=[code for code, *_ in SYSTEM_ROLES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("rbac", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_roles, unseed_roles),
    ]
