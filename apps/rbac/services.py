"""Use-case services for the RBAC context.

Business rules (role seeding, permission mapping) live here, never in views.
"""

from typing import Iterable, List

from django.contrib.auth.models import Permission
from django.db import transaction

from .models import SYSTEM_ROLES, Role


@transaction.atomic
def seed_system_roles() -> List[Role]:
    """Idempotently create/refresh the five built-in platform roles."""
    roles: List[Role] = []
    for code, name, description in SYSTEM_ROLES:
        role, _created = Role.objects.update_or_create(
            code=code,
            defaults={
                "name": name,
                "description": description,
                "is_system": True,
            },
        )
        roles.append(role)
    return roles


@transaction.atomic
def set_role_permissions(role: Role, permission_ids: Iterable[int]) -> Role:
    """Replace the permission set granted by ``role`` (role↔permission mapping)."""
    permissions = Permission.objects.filter(id__in=list(permission_ids))
    role.permissions.set(permissions)
    return role
