"""Admin configuration for the routing context."""

from django.contrib import admin

from .models import (
    AgentAvailability,
    AgentProfile,
    AgentSkill,
    AssignmentHistory,
)


class AgentSkillInline(admin.TabularInline):
    model = AgentSkill
    extra = 0


class AgentAvailabilityInline(admin.TabularInline):
    model = AgentAvailability
    extra = 0


@admin.register(AgentProfile)
class AgentProfileAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "department",
        "status",
        "max_concurrent_inquiries",
        "accepts_auto_assignment",
        "is_active",
        "tenant",
    )
    list_filter = ("status", "is_active", "accepts_auto_assignment")
    search_fields = ("user__email", "display_name")
    readonly_fields = ("id", "created_at", "updated_at", "tenant")
    inlines = (AgentSkillInline, AgentAvailabilityInline)


@admin.register(AgentSkill)
class AgentSkillAdmin(admin.ModelAdmin):
    list_display = ("agent", "code", "proficiency", "tenant")
    list_filter = ("proficiency",)
    search_fields = ("code", "name", "agent__user__email")
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(AgentAvailability)
class AgentAvailabilityAdmin(admin.ModelAdmin):
    list_display = ("agent", "weekday", "start_time", "end_time", "is_active", "tenant")
    list_filter = ("weekday", "is_active")
    search_fields = ("agent__user__email",)
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(AssignmentHistory)
class AssignmentHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "inquiry",
        "agent",
        "previous_agent",
        "strategy",
        "is_current",
        "tenant",
        "created_at",
    )
    list_filter = ("strategy", "is_current")
    search_fields = ("inquiry__ticket_number", "agent__email")
    readonly_fields = (
        "id",
        "inquiry",
        "agent",
        "previous_agent",
        "assigned_by",
        "strategy",
        "is_current",
        "note",
        "created_at",
        "updated_at",
        "tenant",
    )
