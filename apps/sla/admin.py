"""Admin configuration for the SLA context."""

from django.contrib import admin

from .models import (
    BusinessHours,
    EscalationEvent,
    EscalationRule,
    SLAInstance,
    SLAPolicy,
    HolidayCalendar,
)


@admin.register(SLAPolicy)
class SLAPolicyAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "priority",
        "first_response_minutes",
        "resolution_minutes",
        "is_default",
        "is_active",
        "tenant",
    )
    list_filter = ("is_default", "is_active")
    search_fields = ("name",)
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(BusinessHours)
class BusinessHoursAdmin(admin.ModelAdmin):
    list_display = ("name", "timezone", "is_default", "is_active", "tenant")
    list_filter = ("is_default", "is_active", "timezone")
    search_fields = ("name",)
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(HolidayCalendar)
class HolidayCalendarAdmin(admin.ModelAdmin):
    list_display = ("name", "is_default", "is_active", "tenant")
    list_filter = ("is_default", "is_active")
    search_fields = ("name",)
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(EscalationRule)
class EscalationRuleAdmin(admin.ModelAdmin):
    list_display = (
        "policy",
        "trigger",
        "order",
        "action",
        "escalate_to",
        "target_priority",
        "is_active",
        "tenant",
    )
    list_filter = ("trigger", "action", "is_active")
    search_fields = ("name", "policy__name")
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(SLAInstance)
class SLAInstanceAdmin(admin.ModelAdmin):
    list_display = (
        "inquiry",
        "policy",
        "status",
        "started_at",
        "first_response_due_at",
        "resolution_due_at",
        "first_response_breached",
        "resolution_breached",
        "tenant",
    )
    list_filter = (
        "status",
        "first_response_breached",
        "resolution_breached",
    )
    search_fields = ("inquiry__ticket_number",)
    readonly_fields = (
        "id",
        "inquiry",
        "policy",
        "status",
        "policy_snapshot",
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
        "created_at",
        "updated_at",
        "tenant",
    )


@admin.register(EscalationEvent)
class EscalationEventAdmin(admin.ModelAdmin):
    list_display = (
        "instance",
        "trigger",
        "level",
        "action",
        "target_user",
        "tenant",
        "created_at",
    )
    list_filter = ("trigger", "action")
    search_fields = ("instance__inquiry__ticket_number", "detail")
    readonly_fields = (
        "id",
        "instance",
        "rule",
        "trigger",
        "level",
        "action",
        "target_user",
        "detail",
        "created_at",
        "updated_at",
        "tenant",
    )
