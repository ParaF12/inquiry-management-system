"""Role-based access control models.

Roles group a set of Django ``Permission`` objects under a business-friendly
name. The five platform roles (Customer, Support Agent, Team Leader, Manager,
System Administrator) are seeded as ``is_system`` roles; additional custom roles
can be created and mapped to any subset of permissions.

Roles are platform-scoped for now; per-tenant role assignments arrive with the
tenancy/membership work (see docs/database-erd.md).
"""

from django.contrib.auth.models import Permission
from django.db import models

from common.models import BaseModel


class RoleCode(models.TextChoices):
    """Canonical codes for the five built-in platform roles."""

    CUSTOMER = "customer", "Customer"
    SUPPORT_AGENT = "support_agent", "Support Agent"
    TEAM_LEADER = "team_leader", "Team Leader"
    MANAGER = "manager", "Manager"
    SYSTEM_ADMIN = "system_admin", "System Administrator"


# Ordered (code, name, description) triples used to seed the system roles.
SYSTEM_ROLES = (
    (RoleCode.CUSTOMER, "Customer", "End user who raises and tracks own inquiries."),
    (RoleCode.SUPPORT_AGENT, "Support Agent", "Handles assigned tickets."),
    (RoleCode.TEAM_LEADER, "Team Leader", "Owns a team's queue and its reports."),
    (RoleCode.MANAGER, "Manager", "Full tenant oversight of tickets, users, SLA."),
    (
        RoleCode.SYSTEM_ADMIN,
        "System Administrator",
        "Platform-wide administration across tenants.",
    ),
)


class Role(BaseModel):
    """A named collection of permissions assignable to users."""

    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True)
    is_system = models.BooleanField(
        default=False,
        help_text="Built-in role essential to the platform; cannot be deleted.",
    )
    permissions = models.ManyToManyField(
        Permission,
        blank=True,
        related_name="roles",
        help_text="Permissions granted to holders of this role.",
    )

    class Meta:
        ordering = ("name",)
        verbose_name = "Role"
        verbose_name_plural = "Roles"

    def __str__(self) -> str:
        return self.name

    @property
    def permission_codes(self) -> set:
        """Return ``app_label.action`` strings for every granted permission."""
        return {
            f"{p.content_type.app_label}.{p.codename}"
            for p in self.permissions.select_related("content_type")
        }
