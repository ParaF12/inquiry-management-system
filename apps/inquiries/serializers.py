"""Serializers for the inquiries context.

Read representations nest compact related objects; write representations accept
primary keys and validate — for every client-supplied relation — that the target
belongs to the tenant resolved for the request (never trust the client).
"""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.customers.models import Customer
from apps.tenants.models import Department
from apps.tenants.selectors import get_active_membership

from . import services
from .models import (
    Inquiry,
    InquiryCategory,
    InquiryPriority,
    InquiryStatusHistory,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Compact nested representations (read-only)
# ---------------------------------------------------------------------------
class UserBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "email", "full_name")
        read_only_fields = fields


class DepartmentBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ("id", "name", "code")
        read_only_fields = fields


class CustomerBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ("id", "name", "email")
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Configuration: categories & priorities
# ---------------------------------------------------------------------------
class InquiryCategorySerializer(serializers.ModelSerializer):
    """Tenant-scoped inquiry category (read/write)."""

    class Meta:
        model = InquiryCategory
        fields = ("id", "name", "code", "description", "is_active", "created_at")
        read_only_fields = ("id", "created_at")

    def validate_code(self, value: str) -> str:
        code = value.lower()
        tenant = self.context["request"].tenant
        queryset = InquiryCategory.all_objects.alive().filter(
            tenant=tenant, code=code
        )
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError(
                "An active category with this code already exists for your tenant."
            )
        return code

    def create(self, validated_data):
        return services.create_category(
            tenant=self.context["request"].tenant, **validated_data
        )


class InquiryPrioritySerializer(serializers.ModelSerializer):
    """Tenant-scoped inquiry priority configuration (read/write)."""

    class Meta:
        model = InquiryPriority
        fields = (
            "id",
            "name",
            "code",
            "level",
            "color",
            "is_default",
            "is_active",
            "created_at",
        )
        read_only_fields = ("id", "created_at")

    def validate_code(self, value: str) -> str:
        code = value.lower()
        tenant = self.context["request"].tenant
        queryset = InquiryPriority.all_objects.alive().filter(
            tenant=tenant, code=code
        )
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError(
                "An active priority with this code already exists for your tenant."
            )
        return code

    def create(self, validated_data):
        return services.create_priority(
            tenant=self.context["request"].tenant, **validated_data
        )

    def update(self, instance, validated_data):
        make_default = validated_data.pop("is_default", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        if make_default:
            services.set_default_priority(instance)
        return instance


# ---------------------------------------------------------------------------
# Status history
# ---------------------------------------------------------------------------
class InquiryStatusHistorySerializer(serializers.ModelSerializer):
    changed_by = UserBriefSerializer(read_only=True)

    class Meta:
        model = InquiryStatusHistory
        fields = (
            "id",
            "from_status",
            "to_status",
            "changed_by",
            "note",
            "created_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Inquiry (read)
# ---------------------------------------------------------------------------
class InquirySerializer(serializers.ModelSerializer):
    """Full inquiry representation (tenant-scoped)."""

    customer = CustomerBriefSerializer(read_only=True)
    category = InquiryCategorySerializer(read_only=True)
    priority = InquiryPrioritySerializer(read_only=True)
    department = DepartmentBriefSerializer(read_only=True)
    assigned_agent = UserBriefSerializer(read_only=True)
    created_by = UserBriefSerializer(read_only=True)

    class Meta:
        model = Inquiry
        fields = (
            "id",
            "ticket_number",
            "subject",
            "description",
            "language",
            "status",
            "customer",
            "category",
            "priority",
            "department",
            "assigned_agent",
            "created_by",
            "resolved_at",
            "closed_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Inquiry (write)
# ---------------------------------------------------------------------------
class _TenantRelationMixin:
    """Validate that a client-supplied relation belongs to the current tenant."""

    def _check_tenant(self, value, label: str):
        if value is None:
            return value
        tenant = self.context["request"].tenant
        if tenant is None or value.tenant_id != tenant.id:
            raise serializers.ValidationError(
                f"{label} must belong to your tenant."
            )
        return value


class InquiryCreateSerializer(_TenantRelationMixin, serializers.ModelSerializer):
    """Create an inquiry. The ticket number and status are assigned server-side."""

    customer = serializers.PrimaryKeyRelatedField(
        queryset=Customer.all_objects.alive(), required=False, allow_null=True
    )
    category = serializers.PrimaryKeyRelatedField(
        queryset=InquiryCategory.all_objects.alive(),
        required=False,
        allow_null=True,
    )
    priority = serializers.PrimaryKeyRelatedField(
        queryset=InquiryPriority.all_objects.alive(),
        required=False,
        allow_null=True,
    )
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.all_objects.alive(), required=False, allow_null=True
    )
    assigned_agent = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = Inquiry
        fields = (
            "subject",
            "description",
            "language",
            "customer",
            "category",
            "priority",
            "department",
            "assigned_agent",
        )

    def validate_customer(self, value):
        return self._check_tenant(value, "Customer")

    def validate_category(self, value):
        return self._check_tenant(value, "Category")

    def validate_priority(self, value):
        return self._check_tenant(value, "Priority")

    def validate_department(self, value):
        return self._check_tenant(value, "Department")

    def validate_assigned_agent(self, value):
        if value is None:
            return value
        tenant = self.context["request"].tenant
        if get_active_membership(value, tenant) is None:
            raise serializers.ValidationError(
                "Assigned agent must be a member of your tenant."
            )
        return value

    def create(self, validated_data):
        request = self.context["request"]
        return services.create_inquiry(
            tenant=request.tenant, actor=request.user, **validated_data
        )


class InquiryUpdateSerializer(_TenantRelationMixin, serializers.ModelSerializer):
    """Update an inquiry. A status change is validated against the state machine."""

    category = serializers.PrimaryKeyRelatedField(
        queryset=InquiryCategory.all_objects.alive(),
        required=False,
        allow_null=True,
    )
    priority = serializers.PrimaryKeyRelatedField(
        queryset=InquiryPriority.all_objects.alive(),
        required=False,
        allow_null=True,
    )
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.all_objects.alive(), required=False, allow_null=True
    )
    assigned_agent = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = Inquiry
        fields = (
            "subject",
            "description",
            "language",
            "category",
            "priority",
            "department",
            "assigned_agent",
            "status",
        )

    def validate_category(self, value):
        return self._check_tenant(value, "Category")

    def validate_priority(self, value):
        return self._check_tenant(value, "Priority")

    def validate_department(self, value):
        return self._check_tenant(value, "Department")

    def validate_assigned_agent(self, value):
        if value is None:
            return value
        tenant = self.context["request"].tenant
        if get_active_membership(value, tenant) is None:
            raise serializers.ValidationError(
                "Assigned agent must be a member of your tenant."
            )
        return value

    def validate_status(self, value):
        instance = self.instance
        if instance is not None and not services.is_transition_allowed(
            instance.status, value
        ):
            raise serializers.ValidationError(
                f"Cannot move inquiry from '{instance.status}' to '{value}'."
            )
        return value

    def update(self, instance, validated_data):
        request = self.context["request"]
        return services.update_inquiry(
            instance, actor=request.user, **validated_data
        )


class InquiryActionSerializer(serializers.Serializer):
    """Optional payload for the resolve/close actions."""

    note = serializers.CharField(required=False, allow_blank=True, default="")
