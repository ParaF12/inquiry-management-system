"""Serializers for the SLA context.

Read representations nest compact related objects; write representations accept
primary keys and validate that every client-supplied relation belongs to the
tenant resolved for the request (never trust the client). Active-uniqueness
(name per tenant, one default per priority) is validated at the serializer level
so a duplicate returns ``400`` rather than a raw ``IntegrityError`` (``500``).
"""

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.inquiries.models import Inquiry, InquiryPriority, InquiryStatus
from apps.inquiries.serializers import (
    InquiryPrioritySerializer,
    UserBriefSerializer,
)
from apps.tenants.selectors import get_active_membership

from .business_hours import parse_hhmm
from .models import (
    BusinessHours,
    EscalationAction,
    EscalationEvent,
    EscalationRule,
    SLAInstance,
    SLAPolicy,
    HolidayCalendar,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Helpers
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
            raise serializers.ValidationError(f"{label} must belong to your tenant.")
        return value


class InquiryBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Inquiry
        fields = ("id", "ticket_number", "subject", "status")
        read_only_fields = fields


class BusinessHoursBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = BusinessHours
        fields = ("id", "name", "timezone")
        read_only_fields = fields


class HolidayCalendarBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = HolidayCalendar
        fields = ("id", "name")
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Business hours / holiday calendars
# ---------------------------------------------------------------------------
class BusinessHoursSerializer(_TenantRelationMixin, serializers.ModelSerializer):
    """A weekly working calendar (read/write)."""

    class Meta:
        model = BusinessHours
        fields = (
            "id",
            "name",
            "timezone",
            "schedule",
            "is_default",
            "is_active",
            "created_at",
        )
        read_only_fields = ("id", "created_at")

    def validate_schedule(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("Schedule must be a list of windows.")
        for item in value:
            if not isinstance(item, dict):
                raise serializers.ValidationError("Each window must be an object.")
            weekday = item.get("weekday")
            if not isinstance(weekday, int) or not 0 <= weekday <= 6:
                raise serializers.ValidationError(
                    "Each window needs a weekday between 0 (Mon) and 6 (Sun)."
                )
            start = parse_hhmm(item.get("start"))
            end = parse_hhmm(item.get("end"))
            if start is None or end is None or end <= start:
                raise serializers.ValidationError(
                    "Each window needs a valid start/end time (end after start)."
                )
        return value

    def validate_name(self, value: str) -> str:
        queryset = BusinessHours.all_objects.alive().filter(
            tenant=self._tenant(), name=value
        )
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError(
                "An active business-hours calendar with this name already exists."
            )
        return value


class HolidayCalendarSerializer(_TenantRelationMixin, serializers.ModelSerializer):
    """A named set of non-working dates (read/write)."""

    class Meta:
        model = HolidayCalendar
        fields = (
            "id",
            "name",
            "holidays",
            "is_default",
            "is_active",
            "created_at",
        )
        read_only_fields = ("id", "created_at")

    def validate_holidays(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("Holidays must be a list of dates.")
        for item in value:
            raw = item.get("date") if isinstance(item, dict) else item
            if not raw or not isinstance(raw, str):
                raise serializers.ValidationError(
                    "Each holiday needs a 'YYYY-MM-DD' date."
                )
            try:
                year, month, day = (int(part) for part in raw.split("-"))
            except (TypeError, ValueError):
                raise serializers.ValidationError(
                    f"'{raw}' is not a valid 'YYYY-MM-DD' date."
                )
            if not (1 <= month <= 12 and 1 <= day <= 31):
                raise serializers.ValidationError(f"'{raw}' is not a valid date.")
        return value

    def validate_name(self, value: str) -> str:
        queryset = HolidayCalendar.all_objects.alive().filter(
            tenant=self._tenant(), name=value
        )
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError(
                "An active holiday calendar with this name already exists."
            )
        return value


# ---------------------------------------------------------------------------
# SLA policy
# ---------------------------------------------------------------------------
class SLAPolicySerializer(serializers.ModelSerializer):
    """Full SLA policy (read)."""

    priority = InquiryPrioritySerializer(read_only=True)
    business_hours = BusinessHoursBriefSerializer(read_only=True)
    holiday_calendar = HolidayCalendarBriefSerializer(read_only=True)

    class Meta:
        model = SLAPolicy
        fields = (
            "id",
            "name",
            "priority",
            "business_hours",
            "holiday_calendar",
            "first_response_minutes",
            "resolution_minutes",
            "warning_threshold_percent",
            "pause_statuses",
            "is_default",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class SLAPolicyWriteSerializer(_TenantRelationMixin, serializers.ModelSerializer):
    """Create/update an SLA policy using primary keys."""

    priority = serializers.PrimaryKeyRelatedField(
        queryset=InquiryPriority.all_objects.alive(),
        required=False,
        allow_null=True,
    )
    business_hours = serializers.PrimaryKeyRelatedField(
        queryset=BusinessHours.all_objects.alive(),
        required=False,
        allow_null=True,
    )
    holiday_calendar = serializers.PrimaryKeyRelatedField(
        queryset=HolidayCalendar.all_objects.alive(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = SLAPolicy
        fields = (
            "name",
            "priority",
            "business_hours",
            "holiday_calendar",
            "first_response_minutes",
            "resolution_minutes",
            "warning_threshold_percent",
            "pause_statuses",
            "is_default",
            "is_active",
        )

    def validate_priority(self, value):
        return self._check_tenant(value, "Priority")

    def validate_business_hours(self, value):
        return self._check_tenant(value, "Business hours")

    def validate_holiday_calendar(self, value):
        return self._check_tenant(value, "Holiday calendar")

    def validate_pause_statuses(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("pause_statuses must be a list.")
        valid = set(InquiryStatus.values)
        unknown = [item for item in value if item not in valid]
        if unknown:
            raise serializers.ValidationError(
                f"Unknown inquiry status(es): {', '.join(map(str, unknown))}."
            )
        return value

    def validate_first_response_minutes(self, value):
        if value < 1:
            raise serializers.ValidationError("Must be at least 1 minute.")
        return value

    def validate_resolution_minutes(self, value):
        if value < 1:
            raise serializers.ValidationError("Must be at least 1 minute.")
        return value

    def validate_warning_threshold_percent(self, value):
        if not 1 <= value <= 100:
            raise serializers.ValidationError("Must be between 1 and 100.")
        return value

    def validate_name(self, value: str) -> str:
        queryset = SLAPolicy.all_objects.alive().filter(
            tenant=self._tenant(), name=value
        )
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError(
                "An active SLA policy with this name already exists."
            )
        return value

    def validate(self, attrs):
        if attrs.get("is_default"):
            priority = attrs.get("priority", getattr(self.instance, "priority", None))
            queryset = SLAPolicy.all_objects.alive().filter(
                tenant=self._tenant(), is_default=True, priority=priority
            )
            if self.instance is not None:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                raise serializers.ValidationError(
                    {"is_default": "A default policy already exists for this target."}
                )
        return attrs


# ---------------------------------------------------------------------------
# Escalation rules & events
# ---------------------------------------------------------------------------
class EscalationRuleSerializer(serializers.ModelSerializer):
    """An ordered escalation rule (read)."""

    policy = serializers.PrimaryKeyRelatedField(read_only=True)
    escalate_to = UserBriefSerializer(read_only=True)
    target_priority = InquiryPrioritySerializer(read_only=True)

    class Meta:
        model = EscalationRule
        fields = (
            "id",
            "policy",
            "name",
            "trigger",
            "order",
            "action",
            "escalate_to",
            "target_priority",
            "is_active",
            "created_at",
        )
        read_only_fields = fields


class EscalationRuleWriteSerializer(_TenantRelationMixin, serializers.ModelSerializer):
    """Create/update an escalation rule using primary keys."""

    escalate_to = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), required=False, allow_null=True
    )
    target_priority = serializers.PrimaryKeyRelatedField(
        queryset=InquiryPriority.all_objects.alive(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = EscalationRule
        fields = (
            "policy",
            "name",
            "trigger",
            "order",
            "action",
            "escalate_to",
            "target_priority",
            "is_active",
        )

    def validate_policy(self, value):
        return self._check_tenant(value, "Policy")

    def validate_target_priority(self, value):
        return self._check_tenant(value, "Priority")

    def validate_escalate_to(self, value):
        if value is None:
            return value
        if get_active_membership(value, self._tenant()) is None:
            raise serializers.ValidationError(
                "User must be an active member of your tenant."
            )
        return value

    def validate(self, attrs):
        action = attrs.get("action", getattr(self.instance, "action", None))
        escalate_to = attrs.get(
            "escalate_to", getattr(self.instance, "escalate_to", None)
        )
        target_priority = attrs.get(
            "target_priority", getattr(self.instance, "target_priority", None)
        )
        if action == EscalationAction.REASSIGN and escalate_to is None:
            raise serializers.ValidationError(
                {"escalate_to": "A target agent is required to reassign."}
            )
        if action == EscalationAction.RAISE_PRIORITY and target_priority is None:
            raise serializers.ValidationError(
                {"target_priority": "A target priority is required to raise it."}
            )
        policy = attrs.get("policy", getattr(self.instance, "policy", None))
        trigger = attrs.get("trigger", getattr(self.instance, "trigger", None))
        order = attrs.get("order", getattr(self.instance, "order", None))
        if policy is not None and trigger is not None and order is not None:
            queryset = EscalationRule.all_objects.alive().filter(
                tenant=self._tenant(), policy=policy, trigger=trigger, order=order
            )
            if self.instance is not None:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                raise serializers.ValidationError(
                    {"order": "A rule with this trigger and order already exists."}
                )
        return attrs


class EscalationEventSerializer(serializers.ModelSerializer):
    """An append-only escalation event (read)."""

    target_user = UserBriefSerializer(read_only=True)

    class Meta:
        model = EscalationEvent
        fields = (
            "id",
            "instance",
            "rule",
            "trigger",
            "level",
            "action",
            "target_user",
            "detail",
            "created_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------------
# SLA instances & reporting
# ---------------------------------------------------------------------------
class SLAInstanceSerializer(serializers.ModelSerializer):
    """The live SLA clock for an inquiry (read)."""

    inquiry = InquiryBriefSerializer(read_only=True)
    policy = serializers.SerializerMethodField()

    class Meta:
        model = SLAInstance
        fields = (
            "id",
            "inquiry",
            "policy",
            "status",
            "started_at",
            "first_response_due_at",
            "resolution_due_at",
            "first_responded_at",
            "resolved_at",
            "paused_at",
            "total_paused_seconds",
            "warning_sent_at",
            "breached_at",
            "first_response_breached",
            "resolution_breached",
            "last_evaluated_at",
            "first_response_met",
            "resolution_met",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_policy(self, obj):
        if obj.policy_id is None:
            return None
        return {"id": obj.policy_id, "name": obj.policy.name}


class SLAReportSerializer(serializers.Serializer):
    """Tenant SLA performance summary (read)."""

    total = serializers.IntegerField()
    active = serializers.IntegerField()
    paused = serializers.IntegerField()
    met = serializers.IntegerField()
    breached = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    warning_sent = serializers.IntegerField()
    first_response_breached = serializers.IntegerField()
    resolution_breached = serializers.IntegerField()
    overdue = serializers.IntegerField()
    met_rate = serializers.IntegerField()
    breach_rate = serializers.IntegerField()
    first_response_breach_rate = serializers.IntegerField()
    avg_first_response_minutes = serializers.IntegerField()
    avg_resolution_minutes = serializers.IntegerField()


class SLAActionSerializer(serializers.Serializer):
    """Optional payload for the manual pause/resume actions."""

    note = serializers.CharField(required=False, allow_blank=True, default="")
