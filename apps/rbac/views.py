"""RBAC API views (role & permission management).

Views stay thin: they authorize and delegate to services/selectors. Role and
permission management is restricted to Managers and System Administrators.
"""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .models import Role
from .permissions import IsManagerOrAdmin
from .selectors import list_permissions
from .serializers import (
    PermissionSerializer,
    RolePermissionsUpdateSerializer,
    RoleSerializer,
)
from .services import set_role_permissions


@extend_schema_view(
    list=extend_schema(summary="List roles", tags=["rbac"]),
    create=extend_schema(summary="Create a role", tags=["rbac"]),
    retrieve=extend_schema(summary="Retrieve a role", tags=["rbac"]),
    update=extend_schema(summary="Update a role", tags=["rbac"]),
    partial_update=extend_schema(summary="Partially update a role", tags=["rbac"]),
    destroy=extend_schema(summary="Delete a role", tags=["rbac"]),
)
class RoleViewSet(viewsets.ModelViewSet):
    """CRUD for roles plus explicit role↔permission mapping."""

    queryset = Role.objects.prefetch_related("permissions__content_type")
    serializer_class = RoleSerializer
    permission_classes = [IsManagerOrAdmin]
    search_fields = ("name", "code", "description")
    filterset_fields = ("is_system",)
    ordering_fields = ("name", "code")

    def destroy(self, request, *args, **kwargs):
        role = self.get_object()
        if role.is_system:
            raise ValidationError(
                {"detail": "System roles cannot be deleted."}
            )
        return super().destroy(request, *args, **kwargs)

    @extend_schema(
        request=RolePermissionsUpdateSerializer,
        responses=RoleSerializer,
        summary="Replace the permissions granted by a role",
        tags=["rbac"],
    )
    @action(detail=True, methods=["post"], url_path="permissions")
    def set_permissions(self, request, *args, **kwargs):
        role = self.get_object()
        serializer = RolePermissionsUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        permission_ids = [p.id for p in serializer.validated_data["permissions"]]
        set_role_permissions(role, permission_ids)
        role.refresh_from_db()
        return Response(RoleSerializer(role).data)


@extend_schema_view(
    list=extend_schema(summary="List permission catalogue", tags=["rbac"]),
    retrieve=extend_schema(summary="Retrieve a permission", tags=["rbac"]),
)
class PermissionViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only view of the permission catalogue (for role mapping UIs)."""

    queryset = list_permissions()
    serializer_class = PermissionSerializer
    permission_classes = [IsManagerOrAdmin]
    search_fields = ("name", "codename")
    filterset_fields = ("content_type__app_label",)
