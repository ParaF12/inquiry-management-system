"""Serializers for the RBAC context."""

from django.contrib.auth.models import Permission
from rest_framework import serializers

from .models import Role


class PermissionSerializer(serializers.ModelSerializer):
    """Read-only representation of a Django permission catalogue entry."""

    app_label = serializers.CharField(
        source="content_type.app_label", read_only=True
    )
    full_code = serializers.SerializerMethodField()

    class Meta:
        model = Permission
        fields = ("id", "name", "codename", "app_label", "full_code")
        read_only_fields = fields

    def get_full_code(self, obj: Permission) -> str:
        return f"{obj.content_type.app_label}.{obj.codename}"


class RoleSerializer(serializers.ModelSerializer):
    """Read/write serializer for roles and their permission mapping."""

    permissions = serializers.PrimaryKeyRelatedField(
        queryset=Permission.objects.all(),
        many=True,
        required=False,
    )
    permission_codes = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Role
        fields = (
            "id",
            "code",
            "name",
            "description",
            "is_system",
            "permissions",
            "permission_codes",
        )
        read_only_fields = ("id", "is_system", "permission_codes")

    def get_permission_codes(self, obj: Role) -> list:
        return sorted(obj.permission_codes)


class RolePermissionsUpdateSerializer(serializers.Serializer):
    """Payload for the explicit role↔permission mapping action."""

    permissions = serializers.PrimaryKeyRelatedField(
        queryset=Permission.objects.all(),
        many=True,
    )
