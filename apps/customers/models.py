"""Customer & company models (the ``customers`` bounded context).

Every record is tenant-scoped by inheriting
:class:`~apps.tenants.models.TenantScopedModel`, which supplies the ``tenant``
discriminator, the tenant-aware default manager and soft-delete behaviour.
"""

from django.db import models
from django.db.models import Q, UniqueConstraint

from apps.tenants.models import TenantScopedModel


class CustomerType(models.TextChoices):
    """Whether a customer row represents an end customer or a contact person."""

    CUSTOMER = "customer", "Customer"
    CONTACT = "contact", "Contact"


class Company(TenantScopedModel):
    """An organisation that customers belong to (tenant-scoped)."""

    name = models.CharField(max_length=255)
    domain = models.CharField(max_length=255, blank=True)
    custom_fields = models.JSONField(default=dict, blank=True)
    address = models.TextField(blank=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "Company"
        verbose_name_plural = "Companies"
        constraints = [
            UniqueConstraint(
                fields=["tenant", "name"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_company_name_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Customer(TenantScopedModel):
    """A customer or contact belonging to a tenant (optionally to a company)."""

    company = models.ForeignKey(
        Company,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="customers",
    )
    name = models.CharField(max_length=255)
    email = models.EmailField(blank=True, db_index=True)
    phone = models.CharField(max_length=64, blank=True)
    type = models.CharField(
        max_length=16,
        choices=CustomerType.choices,
        default=CustomerType.CUSTOMER,
        db_index=True,
    )
    locale = models.CharField(max_length=16, blank=True)
    timezone = models.CharField(max_length=64, blank=True)
    custom_fields = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        verbose_name = "Customer"
        verbose_name_plural = "Customers"
        constraints = [
            # A tenant may not have two live customers sharing an email address.
            UniqueConstraint(
                fields=["tenant", "email"],
                condition=~Q(email="") & Q(deleted_at__isnull=True),
                name="uniq_active_customer_email_per_tenant",
            ),
        ]

    def __str__(self) -> str:
        return self.name
