"""Admin configuration for the tenants context."""

from django.contrib import admin

from .models import Department, Membership, Tenant


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "status", "plan", "created_at")
    list_filter = ("status", "plan")
    search_fields = ("name", "slug")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "tenant", "parent", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "code")
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "tenant", "status", "is_default", "joined_at")
    list_filter = ("status", "is_default")
    search_fields = ("user__email", "tenant__name")
    filter_horizontal = ("roles",)
    readonly_fields = ("id", "created_at", "updated_at", "tenant")
