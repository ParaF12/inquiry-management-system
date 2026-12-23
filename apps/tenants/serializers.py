"""Serializers for the tenants context.

Responses never expose another tenant's data: tenant-scoped serializers rely on
the view's tenant-bound queryset for object lookups, and any client-supplied
relation (e.g. a department) is validated to belong to the current tenant.
"""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.rbac.models import Role

from .models import Department, Membership, MembershipStatus, Tenant

User = get_user_model()


def _validate_role_codes(value):
    """Ensure every supplied role code exists (unknown codes are rejected)."""
    known = set(Role.objects.values_list("code", flat=True))
    unknown = [code for code in value if code not in known]
    if unknown:
        raise serializers.ValidationError(
            f"Unknown role code(s): {', '.join(sorted(unknown))}."
        )
    return value


# ---------------------------------------------------------------------------
# Tenant
# ---------------------------------------------------------------------------
class TenantSerializer(serializers.ModelSerializer):
    """Read/write representation of a tenant (platform administration)."""

    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = Tenant
        fields = (
            "id",
            "name",
            "slug",
            "status",
            "plan",
            "timezone",
            "settings",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "is_active", "created_at", "updated_at")


class TenantConfigSerializer(serializers.ModelSerializer):
    """A tenant together with its *effective* (defaults + overrides) config."""

    config = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = (
            "id",
            "name",
            "slug",
            "status",
            "plan",
            "timezone",
            "settings",
            "config",
        )

    def get_config(self, obj: Tenant) -> dict:
        return obj.config


class TenantConfigUpdateSerializer(serializers.Serializer):
    """Payload for merging updates into a tenant's stored settings document."""

    settings = serializers.DictField()


# ---------------------------------------------------------------------------
# Department
# ---------------------------------------------------------------------------
class DepartmentSerializer(serializers.ModelSerializer):
    """Tenant-scoped organisational unit."""

    parent = serializers.PrimaryKeyRelatedField(
        queryset=Department.all_objects.alive(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Department
        fields = ("id", "name", "code", "parent", "is_active", "created_at")
        read_only_fields = ("id", "created_at")

    def validate_parent(self, value):
        # A department's parent must belong to the same (current) tenant.
        if value is None:
            return value
        tenant = self.context["request"].tenant
        if tenant is None or value.tenant_id != tenant.id:
            raise serializers.ValidationError(
                "Parent department must belong to your tenant."
            )
        return value

    def validate_code(self, value: str) -> str:
        return value.lower()


# ---------------------------------------------------------------------------
# Membership
# ---------------------------------------------------------------------------
class MembershipUserSerializer(serializers.ModelSerializer):
    """Minimal, non-sensitive user representation nested in a membership."""

    class Meta:
        model = User
        fields = ("id", "email", "full_name")
        read_only_fields = fields


class MembershipSerializer(serializers.ModelSerializer):
    """Read representation of a membership (tenant-scoped roles included)."""

    user = MembershipUserSerializer(read_only=True)
    role_codes = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = (
            "id",
            "user",
            "department",
            "status",
            "roles",
            "role_codes",
            "is_default",
            "joined_at",
        )
        read_only_fields = fields

    def get_role_codes(self, obj: Membership) -> list:
        return sorted(obj.role_codes)


class MembershipCreateSerializer(serializers.Serializer):
    """Add a (global) user to the current tenant with tenant-scoped roles."""

    user_email = serializers.EmailField()
    roles = serializers.ListField(
        child=serializers.SlugField(max_length=64),
        required=False,
        default=list,
    )
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.all_objects.alive(),
        required=False,
        allow_null=True,
    )
    status = serializers.ChoiceField(
        choices=MembershipStatus.choices, default=MembershipStatus.ACTIVE
    )
    is_default = serializers.BooleanField(required=False, default=False)

    def validate_user_email(self, value: str):
        user = User.objects.filter(email__iexact=value).first()
        if user is None:
            raise serializers.ValidationError(
                "No user with this email address exists."
            )
        return user

    def validate_roles(self, value: list) -> list:
        return _validate_role_codes(value)

    def validate_department(self, value):
        if value is None:
            return value
        tenant = self.context["request"].tenant
        if tenant is None or value.tenant_id != tenant.id:
            raise serializers.ValidationError(
                "Department must belong to your tenant."
            )
        return value

    def validate(self, attrs: dict) -> dict:
        tenant = self.context["request"].tenant
        user = attrs["user_email"]
        if Membership.all_objects.alive().filter(tenant=tenant, user=user).exists():
            raise serializers.ValidationError(
                {"user_email": "This user is already a member of the tenant."}
            )
        return attrs

    def create(self, validated_data: dict) -> Membership:
        from .services import add_membership

        return add_membership(
            tenant=self.context["request"].tenant,
            user=validated_data["user_email"],
            role_codes=validated_data.get("roles") or [],
            department=validated_data.get("department"),
            status=validated_data.get("status", MembershipStatus.ACTIVE),
            is_default=validated_data.get("is_default", False),
        )


class MembershipRolesUpdateSerializer(serializers.Serializer):
    """Payload for replacing a membership's tenant-scoped roles."""

    roles = serializers.ListField(
        child=serializers.SlugField(max_length=64), allow_empty=True
    )

    def validate_roles(self, value: list) -> list:
        return _validate_role_codes(value)


class MembershipStatusUpdateSerializer(serializers.Serializer):
    """Payload for changing a membership's status."""

    status = serializers.ChoiceField(choices=MembershipStatus.choices)
