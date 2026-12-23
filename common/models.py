"""Reusable abstract base models.

Concrete models across the project inherit these to keep primary keys,
timestamps and soft-delete behaviour consistent.
"""

import uuid

from django.db import models
from django.utils import timezone


class UUIDModel(models.Model):
    """Primary key as a UUID (globally unique, safe for multi-tenant merges)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampedModel(models.Model):
    """Adds immutable ``created_at`` and self-updating ``updated_at``."""

    created_at = models.DateTimeField(
        default=timezone.now, editable=False, db_index=True
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SoftDeleteQuerySet(models.QuerySet):
    """QuerySet helpers for soft-deletable models."""

    def alive(self) -> "SoftDeleteQuerySet":
        return self.filter(deleted_at__isnull=True)

    def dead(self) -> "SoftDeleteQuerySet":
        return self.filter(deleted_at__isnull=False)


class SoftDeleteModel(models.Model):
    """Soft-delete support: rows are marked rather than removed."""

    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    objects = SoftDeleteQuerySet.as_manager()

    class Meta:
        abstract = True

    def delete(self, using=None, keep_parents=False):  # pragma: no cover
        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at"])

    def hard_delete(self):  # pragma: no cover
        super().delete()


class BaseModel(UUIDModel, TimeStampedModel):
    """Convenience base: UUID pk + timestamps."""

    class Meta:
        abstract = True
