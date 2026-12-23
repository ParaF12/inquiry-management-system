"""Customer & company API views (tenant-scoped).

Reads are available to any member of the resolved tenant; writes require
Support Agent or above *within that tenant*.
"""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated

from apps.tenants.mixins import TenantScopedModelViewSet
from apps.tenants.permissions import IsTenantMember, IsTenantSupportAgentOrAbove

from .selectors import list_companies, list_customers
from .serializers import CompanySerializer, CustomerSerializer


class TenantReadWritePermissionMixin:
    """Allow reads to any tenant member, writes to Support Agent or above."""

    def get_permissions(self):
        base = [IsAuthenticated(), IsTenantMember()]
        if self.request.method in SAFE_METHODS:
            return base
        return base + [IsTenantSupportAgentOrAbove()]


@extend_schema_view(
    list=extend_schema(summary="List companies", tags=["customers"]),
    create=extend_schema(summary="Create a company", tags=["customers"]),
    retrieve=extend_schema(summary="Retrieve a company", tags=["customers"]),
    update=extend_schema(summary="Update a company", tags=["customers"]),
    partial_update=extend_schema(summary="Partially update a company", tags=["customers"]),
    destroy=extend_schema(summary="Delete a company", tags=["customers"]),
)
class CompanyViewSet(TenantReadWritePermissionMixin, TenantScopedModelViewSet):
    """Tenant-scoped companies."""

    serializer_class = CompanySerializer
    search_fields = ("name", "domain")
    ordering_fields = ("name", "created_at")

    def get_queryset(self):
        # Re-evaluated per request so TenantManager applies the bound tenant.
        return list_companies()

    def perform_create(self, serializer):
        serializer.save(tenant=self.request.tenant)


@extend_schema_view(
    list=extend_schema(summary="List customers", tags=["customers"]),
    create=extend_schema(summary="Create a customer", tags=["customers"]),
    retrieve=extend_schema(summary="Retrieve a customer", tags=["customers"]),
    update=extend_schema(summary="Update a customer", tags=["customers"]),
    partial_update=extend_schema(summary="Partially update a customer", tags=["customers"]),
    destroy=extend_schema(summary="Delete a customer", tags=["customers"]),
)
class CustomerViewSet(TenantReadWritePermissionMixin, TenantScopedModelViewSet):
    """Tenant-scoped customers."""

    serializer_class = CustomerSerializer
    search_fields = ("name", "email", "phone")
    filterset_fields = ("type", "is_active", "company")
    ordering_fields = ("name", "created_at")

    def get_queryset(self):
        # Re-evaluated per request so TenantManager applies the bound tenant.
        return list_customers()

    def perform_create(self, serializer):
        serializer.save(tenant=self.request.tenant)
