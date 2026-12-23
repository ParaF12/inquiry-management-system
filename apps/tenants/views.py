"""Tenant API views.

* ``TenantViewSet`` — platform administration of tenants (System Administrator).
* ``DepartmentViewSet`` / ``MembershipViewSet`` — tenant-scoped administration,
  restricted to Managers/Admins *within the resolved tenant*.

Views stay thin: they authorize, validate via serializers, delegate to
services, and shape the response.
"""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response

from apps.rbac.models import RoleCode
from apps.rbac.permissions import IsSystemAdmin

from .mixins import TenantScopedModelViewSet, TenantScopedViewMixin
from .permissions import IsTenantManagerOrAdmin, IsTenantMember
from .selectors import list_departments, list_memberships, list_tenants
from .serializers import (
    DepartmentSerializer,
    MembershipCreateSerializer,
    MembershipRolesUpdateSerializer,
    MembershipSerializer,
    MembershipStatusUpdateSerializer,
    TenantConfigSerializer,
    TenantConfigUpdateSerializer,
    TenantSerializer,
)
from .services import (
    set_membership_roles,
    set_membership_status,
    update_tenant_settings,
)


@extend_schema_view(
    list=extend_schema(summary="List tenants", tags=["tenants"]),
    create=extend_schema(summary="Create a tenant", tags=["tenants"]),
    retrieve=extend_schema(summary="Retrieve a tenant", tags=["tenants"]),
    update=extend_schema(summary="Update a tenant", tags=["tenants"]),
    partial_update=extend_schema(summary="Partially update a tenant", tags=["tenants"]),
    destroy=extend_schema(summary="Delete a tenant", tags=["tenants"]),
)
class TenantViewSet(TenantScopedViewMixin, viewsets.ModelViewSet):
    """Platform administration of tenants (System Administrator only)."""

    queryset = list_tenants()
    serializer_class = TenantSerializer
    search_fields = ("name", "slug")
    filterset_fields = ("status", "plan")
    ordering_fields = ("name", "created_at")

    def get_permissions(self):
        # ``current`` only needs the caller to be authenticated (and to have a
        # resolved membership); reading a tenant's config requires an explicit
        # access check (see ``_is_tenant_accessible``); everything else is
        # platform-admin-only.
        if self.action == "current":
            return [IsAuthenticated()]
        if self.action == "config" and self.request.method in SAFE_METHODS:
            return [IsAuthenticated()]
        return [IsSystemAdmin()]

    def _is_tenant_accessible(self, tenant) -> bool:
        """True when the caller may address ``tenant`` directly.

        Platform administrators (superuser or the System Administrator role)
        may address any tenant; everyone else may only address the tenant that
        was resolved from their own membership for this request.
        """
        user = self.request.user
        if getattr(user, "is_superuser", False):
            return True
        if user.has_role(RoleCode.SYSTEM_ADMIN):
            return True
        bound = getattr(self.request, "tenant", None)
        return bound is not None and bound.pk == tenant.pk

    @extend_schema(
        responses=TenantConfigSerializer,
        summary="The caller's active tenant and its effective configuration",
        tags=["tenants"],
    )
    @action(detail=False, methods=["get"])
    def current(self, request, *args, **kwargs):
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            raise PermissionDenied(
                "No active tenant membership could be resolved for this account."
            )
        return Response(TenantConfigSerializer(tenant).data)

    @extend_schema(
        request=TenantConfigUpdateSerializer,
        responses=TenantConfigSerializer,
        summary="Read or update a tenant's configuration",
        tags=["tenants"],
    )
    @action(detail=True, methods=["get", "patch"], url_path="config")
    def config(self, request, *args, **kwargs):
        tenant = self.get_object()
        # Never disclose another tenant's configuration to a non-member: reply
        # with 404 (not 403) so tenant existence is not leaked.
        if not self._is_tenant_accessible(tenant):
            raise NotFound("No Tenant matches the given query.")
        if request.method == "PATCH":
            serializer = TenantConfigUpdateSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            update_tenant_settings(tenant, serializer.validated_data["settings"])
            tenant.refresh_from_db()
        return Response(TenantConfigSerializer(tenant).data)


@extend_schema_view(
    list=extend_schema(summary="List departments", tags=["tenants"]),
    create=extend_schema(summary="Create a department", tags=["tenants"]),
    retrieve=extend_schema(summary="Retrieve a department", tags=["tenants"]),
    update=extend_schema(summary="Update a department", tags=["tenants"]),
    partial_update=extend_schema(summary="Partially update a department", tags=["tenants"]),
    destroy=extend_schema(summary="Delete a department", tags=["tenants"]),
)
class DepartmentViewSet(TenantScopedModelViewSet):
    """Tenant-scoped departments (Manager/Admin within the tenant)."""

    serializer_class = DepartmentSerializer
    permission_classes = [IsAuthenticated, IsTenantMember, IsTenantManagerOrAdmin]
    search_fields = ("name", "code")
    filterset_fields = ("is_active",)
    ordering_fields = ("name", "code")

    def get_queryset(self):
        # Re-evaluated per request so TenantManager applies the bound tenant.
        return list_departments()

    def perform_create(self, serializer):
        serializer.save(tenant=self.request.tenant)


@extend_schema_view(
    list=extend_schema(summary="List memberships", tags=["tenants"]),
    retrieve=extend_schema(summary="Retrieve a membership", tags=["tenants"]),
)
class MembershipViewSet(TenantScopedModelViewSet):
    """Tenant-scoped membership directory (Manager/Admin within the tenant)."""

    serializer_class = MembershipSerializer
    permission_classes = [IsAuthenticated, IsTenantMember, IsTenantManagerOrAdmin]
    search_fields = ("user__email", "user__full_name")
    filterset_fields = ("status", "is_default")
    ordering_fields = ("joined_at", "user__email")

    def get_queryset(self):
        # Re-evaluated per request so TenantManager applies the bound tenant.
        return list_memberships()

    def get_serializer_class(self):
        if self.action == "create":
            return MembershipCreateSerializer
        if self.action == "set_roles":
            return MembershipRolesUpdateSerializer
        if self.action == "set_status":
            return MembershipStatusUpdateSerializer
        return MembershipSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = serializer.save()
        return Response(
            MembershipSerializer(membership).data, status=status.HTTP_201_CREATED
        )

    @extend_schema(
        request=MembershipRolesUpdateSerializer,
        responses=MembershipSerializer,
        summary="Replace a member's tenant roles",
        tags=["tenants"],
    )
    @action(detail=True, methods=["post"], url_path="roles")
    def set_roles(self, request, *args, **kwargs):
        membership = self.get_object()
        serializer = MembershipRolesUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        set_membership_roles(membership, serializer.validated_data["roles"])
        membership.refresh_from_db()
        return Response(MembershipSerializer(membership).data)

    @extend_schema(
        request=MembershipStatusUpdateSerializer,
        responses=MembershipSerializer,
        summary="Change a member's status",
        tags=["tenants"],
    )
    @action(detail=True, methods=["post"], url_path="status")
    def set_status(self, request, *args, **kwargs):
        membership = self.get_object()
        serializer = MembershipStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        set_membership_status(
            membership, status=serializer.validated_data["status"]
        )
        membership.refresh_from_db()
        return Response(MembershipSerializer(membership).data)
