"""Admin configuration for the inquiries context."""

from django.contrib import admin

from .models import (
    Inquiry,
    InquiryCategory,
    InquiryPriority,
    InquiryStatusHistory,
)


@admin.register(InquiryCategory)
class InquiryCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "tenant", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "code")
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(InquiryPriority)
class InquiryPriorityAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "level", "tenant", "is_default", "is_active")
    list_filter = ("is_active", "is_default")
    search_fields = ("name", "code")
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


class InquiryStatusHistoryInline(admin.TabularInline):
    model = InquiryStatusHistory
    extra = 0
    readonly_fields = (
        "from_status",
        "to_status",
        "changed_by",
        "note",
        "created_at",
    )
    can_delete = False


@admin.register(Inquiry)
class InquiryAdmin(admin.ModelAdmin):
    list_display = (
        "ticket_number",
        "subject",
        "status",
        "priority",
        "customer",
        "tenant",
    )
    list_filter = ("status", "priority", "category")
    search_fields = ("ticket_number", "subject", "customer__name")
    readonly_fields = (
        "id",
        "ticket_number",
        "created_by",
        "resolved_at",
        "closed_at",
        "created_at",
        "updated_at",
        "tenant",
    )
    inlines = (InquiryStatusHistoryInline,)


@admin.register(InquiryStatusHistory)
class InquiryStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ("inquiry", "from_status", "to_status", "changed_by", "created_at")
    list_filter = ("to_status",)
    readonly_fields = (
        "id",
        "inquiry",
        "from_status",
        "to_status",
        "changed_by",
        "note",
        "created_at",
        "tenant",
    )
