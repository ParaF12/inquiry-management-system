"""Read/query helpers for the accounts (identity) context."""

from django.contrib.auth import get_user_model
from django.db.models import QuerySet

User = get_user_model()


def list_users() -> QuerySet:
    """All users with roles prefetched for serialization."""
    return User.objects.prefetch_related("roles")


def get_user_by_email(email: str):
    """Case-insensitive lookup; returns ``None`` when absent."""
    return User.objects.filter(email__iexact=email).first()
