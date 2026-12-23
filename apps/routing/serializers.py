"""Serializers for the routing context.

Read representations nest compact related objects; write representations accept
primary keys and validate — for every client-supplied relation — that the target
belongs to the tenant resolved for the request (never trust the client). Active
uniqueness (one profile per member, one skill per agent/code) is validated at
the serializer level so a duplicate returns ``400`` rather than a raw
``IntegrityError`` (``500``).
"""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.inquiries.serializers import (
    DepartmentBriefSerializer,
    UserBriefSerializer,
)
from apps.tenants.models import Department
from apps.tenants.selectors import get_active_membership

from . import services
from .models import (
    AgentAvailability,
    AgentProfile,
    AgentSkill,
    AssignmentHistory,
    AssignmentStrategy,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Tenant-relation validation helper
# ---------------------------------------------------------------------------
class _TenantRelationMixin:
    """Validate that a client-supplied relation belongs to the current tenant."""

    def _tenant(self):
        return self.context["request"].tenant

    def _check_tenant(self, value, label: str):
        if value is None:
            return value
        tenant = self._tenant()
        if tenant is None or value.tenant_id != tenant.id:
            raise serializers.ValidationError(
                f"{label} must belong to your tenant."
            )
        return value


# ---------------------------------------------------------------------------
# Agent skills
# ---------------------------------------------------------------------------
class AgentSkillSerializer(_TenantRelationMixin, serializers.ModelSerializer):
    """A skill held by an agent (read/write)."""

    class Meta:
        model = AgentSkill
        fields = ("id", "agent", "code", "name", "proficiency", "created_at")
        read_only_fields = ("id", "created_at")

    def validate_agent(self, value):
        return self._check_tenant(value, "Agent")

    def validate(self, attrs):
        agent = attrs.get("agent") or getattr(self.instance, "agent", None)
        code = (attrs.get("code") or getattr(self.instance, "code", "")).lower()
        attrs["code"] = code
        if agent is not None:
            queryset = AgentSkill.all_objects.alive().filter(
                tenant=self._tenant(), agent=agent, code=code
            )
            if self.instance is not None:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                raise serializers.ValidationError(
                    {"code": "This agent already has a skill with this code."}
                )
        return attrs

    def create(self, validated_data):
        return services.create_agent_skill(
            tenant=self._tenant(), **validated_data
        )


# ---------------------------------------------------------------------------
# Agent availability
# ---------------------------------------------------------------------------
class AgentAvailabilitySerializer(_TenantRelationMixin, serializers.ModelSerializer):
    """A recurring weekly availability window (read/write)."""

    class Meta:
        model = AgentAvailability
        fields = (
            "id",
            "agent",
            "weekday",
            "start_time",
            "end_time",
            "is_active",
            "created_at",
        )
        read_only_fields = ("id", "created_at")

    def validate_agent(self, value):
        return self._check_tenant(value, "Agent")

    def validate(self, attrs):
        start = attrs.get("start_time") or getattr(
            self.instance, "start_time", None
        )
        end = attrs.get("end_time") or getattr(self.instance, "end_time", None)
        if start is not None and end is not None and end <= start:
            raise serializers.ValidationError(
                {"end_time": "end_time must be after start_time."}
            )
        return attrs

    def create(self, validated_data):
        return services.create_agent_availability(
            tenant=self._tenant(), **validated_data
        )


# ---------------------------------------------------------------------------
# Agent profiles
# ---------------------------------------------------------------------------
class AgentProfileSerializer(serializers.ModelSerializer):
    """Full agent routing profile (read)."""

    user = UserBriefSerializer(read_only=True)
    department = DepartmentBriefSerializer(read_only=True)
    skills = AgentSkillSerializer(many=True, read_only=True)
    current_workload = serializers.SerializerMethodField()

    class Meta:
        model = AgentProfile
        fields = (
            "id",
            "user",
            "department",
            "display_name",
            "status",
            "max_concurrent_inquiries",
            "languages",
            "accepts_auto_assignment",
            "is_active",
            "skills",
            "current_workload",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_current_workload(self, obj) -> int:
        from . import selectors

        workload = self.context.get("workload_map")
        if workload is not None:
            return workload.get(obj.user_id, 0)
        return selectors.agent_workload(obj.user)


class AgentProfileWriteSerializer(
    _TenantRelationMixin, serializers.ModelSerializer
):
    """Create/update an agent routing profile using primary keys."""

    user = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=True
    )
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.all_objects.alive(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = AgentProfile
        fields = (
            "user",
            "department",
            "display_name",
            "status",
            "max_concurrent_inquiries",
            "languages",
            "accepts_auto_assignment",
            "is_active",
        )

    def validate_department(self, value):
        return self._check_tenant(value, "Department")

    def validate_user(self, value):
        tenant = self._tenant()
        if get_active_membership(value, tenant) is None:
            raise serializers.ValidationError(
                "User must be an active member of your tenant."
            )
        queryset = AgentProfile.all_objects.alive().filter(
            tenant=tenant, user=value
        )
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError(
                "This member already has an active agent profile."
            )
        return value

    def validate_max_concurrent_inquiries(self, value):
        if value < 1:
            raise serializers.ValidationError(
                "max_concurrent_inquiries must be at least 1."
            )
        return value

    def create(self, validated_data):
        return services.create_agent_profile(
            tenant=self._tenant(), **validated_data
        )


# ---------------------------------------------------------------------------
# Assignment history
# ---------------------------------------------------------------------------
class AssignmentHistorySerializer(serializers.ModelSerializer):
    agent = UserBriefSerializer(read_only=True)
    previous_agent = UserBriefSerializer(read_only=True)
    assigned_by = UserBriefSerializer(read_only=True)

    class Meta:
        model = AssignmentHistory
        fields = (
            "id",
            "agent",
            "previous_agent",
            "assigned_by",
            "strategy",
            "is_current",
            "note",
            "created_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Assignment actions
# ---------------------------------------------------------------------------
class AssignInquirySerializer(serializers.Serializer):
    """Payload for the assign / reassign actions."""

    strategy = serializers.ChoiceField(
        choices=AssignmentStrategy.choices,
        default=AssignmentStrategy.MANUAL,
    )
    agent = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )
    note = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):  # noqa: D102 - standard DRF hook
        if (
            attrs.get("strategy") == AssignmentStrategy.MANUAL
            and attrs.get("agent") is None
        ):
            raise serializers.ValidationError(
                {"agent": "An agent is required for manual assignment."}
            )
        return attrs
