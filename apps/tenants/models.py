"""Multi-tenancy models.

``Tenant`` is the isolation boundary. Every business record carries a
``tenant`` foreign key and inherits :class:`TenantScopedModel`, which combines
soft-delete with a tenant-aware default manager so queries are scoped to the
caller's tenant automatically.

``Membership`` is the tenant↔user relationship (FR-TEN-04): a global user can
belong to several tenants with *per-tenant* role assignments. ``Department`` is
a tenant-scoped organisational unit.
"""

from django.db import models
from django.db.models import Q, UniqueConstraint
from django.utils import timezone

from common.models import BaseModel, SoftDeleteModel, SoftDeleteQuerySet

from .config import resolve_tenant_settings
from .managers import TenantManager


class TenantStatus(models.TextChoices):
    """Lifecycle states of a tenant organisation."""

    TRIAL = "trial", "Trial"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"


class MembershipStatus(models.TextChoices):
    """Lifecycle states of a user's membership in a tenant."""

    INVITED = "invited", "Invited"
    ACTIVE = "active", "Active"
    DISABLED = "disabled", "Disabled"


class Tenant(BaseModel, SoftDeleteModel):
    """An isolated organisation (workspace) on the shared platform."""

    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=64, db_index=True)
    status = models.CharField(
        max_length=16,
        choices=TenantStatus.choices,
        default=TenantStatus.TRIAL,
        db_index=True,
    )
    plan = models.CharField(max_length=64, default="standard")
    timezone = models.CharField(max_length=64, default="UTC")
    settings = models.JSONField(
        default=dict,
        blank=True,
        help_text="Per-tenant configuration (see apps.tenants.config).",
    )

    class Meta:
        ordering = ("name",)
        verbose_name = "Tenant"
        verbose_name_plural = "Tenants"
        constraints = [
            UniqueConstraint(
                fields=["slug"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_tenant_slug",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def is_active(self) -> bool:
        return self.status == TenantStatus.ACTIVE and self.deleted_at is None

    @property
    def config(self) -> dict:
        """Effective (defaults + overrides) configuration for this tenant."""
        return resolve_tenant_settings(self)


class TenantScopedModel(BaseModel, SoftDeleteModel):
    """Abstract base for every tenant-owned record.

    * ``tenant`` — the isolation discriminator (``PROTECT`` so tenant data is
      never silently cascade-deleted).
    * ``objects`` — :class:`TenantManager`, auto-filtered to the current tenant.
    * ``all_objects`` — unscoped manager for platform-level access only.
    """

    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=True,
        editable=False,
    )

    objects = TenantManager()
    # Unscoped escape hatch (platform administration, resolution, data jobs).
    # Still soft-delete aware, but deliberately *not* tenant-filtered.
    all_objects = SoftDeleteQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        # Default the tenant from the resolved context so callers cannot forget
        # to stamp it. Explicit values always win.
        if self.tenant_id is None:
            from .context import get_current_tenant

            tenant = get_current_tenant()
            if tenant is not None:
                self.tenant_id = tenant.pk
        return super().save(*args, **kwargs)


class Department(TenantScopedModel):
    """A tenant-scoped organisational unit (optionally hierarchical)."""

    name = models.CharField(max_length=255)
    code = models.SlugField(max_length=64)
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "Department"
        verbose_name_plural = "Departments"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "code"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_department_code_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class Membership(TenantScopedModel):
    """A user's membership in a tenant, carrying per-tenant roles."""

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="memberships",
    )
    status = models.CharField(
        max_length=16,
        choices=MembershipStatus.choices,
        default=MembershipStatus.ACTIVE,
        db_index=True,
    )
    roles = models.ManyToManyField(
        "rbac.Role",
        related_name="memberships",
        blank=True,
        help_text="Tenant-scoped roles granted to this member.",
    )
    is_default = models.BooleanField(
        default=False,
        help_text="Preferred tenant for this user when several memberships exist.",
    )
    joined_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("tenant__name", "user__email")
        verbose_name = "Membership"
        verbose_name_plural = "Memberships"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "user"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_membership_per_tenant_user",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} @ {self.tenant_id}"

    @property
    def is_active(self) -> bool:
        return (
            self.status == MembershipStatus.ACTIVE and self.deleted_at is None
        )

    @property
    def role_codes(self) -> set:
        """Per-tenant role codes granted to this member."""
        return set(self.roles.values_list("code", flat=True))

    def has_role(self, *codes: str) -> bool:
        """True if this member holds any of the given (tenant-scoped) roles."""
        return bool(self.role_codes.intersection(codes))
