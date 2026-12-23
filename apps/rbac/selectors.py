"""Read/query helpers for the RBAC context (no business logic)."""

from django.contrib.auth.models import Permission
from django.db.models import QuerySet

from .models import Role


def list_roles() -> QuerySet:
    """All roles with their permissions prefetched for serialization."""
    return Role.objects.prefetch_related("permissions__content_type")


def get_role_by_code(code: str):
    """Return the role with ``code`` or ``None``."""
    return Role.objects.filter(code=code).first()


def list_permissions() -> QuerySet:
    """The full permission catalogue, ordered by app then codename."""
    return Permission.objects.select_related("content_type").order_by(
        "content_type__app_label", "codename"
    )


def roles_for_codes(codes) -> QuerySet:
    """Resolve a set of role codes to Role instances (unknown codes ignored)."""
    return Role.objects.filter(code__in=list(codes))
