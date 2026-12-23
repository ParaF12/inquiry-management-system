"""Admin configuration for the communications context."""

from django.contrib import admin

from .models import InquiryAttachment, InquiryMessage, MessageReadStatus


class InquiryAttachmentInline(admin.TabularInline):
    model = InquiryAttachment
    extra = 0
    readonly_fields = (
        "original_filename",
        "content_type",
        "file_size",
        "created_at",
    )
    can_delete = False


@admin.register(InquiryMessage)
class InquiryMessageAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "inquiry",
        "message_type",
        "is_internal",
        "sender",
        "tenant",
        "created_at",
    )
    list_filter = ("message_type", "is_internal")
    search_fields = ("content", "inquiry__ticket_number")
    readonly_fields = (
        "id",
        "sender",
        "created_at",
        "updated_at",
        "tenant",
    )
    inlines = (InquiryAttachmentInline,)


@admin.register(InquiryAttachment)
class InquiryAttachmentAdmin(admin.ModelAdmin):
    list_display = (
        "original_filename",
        "message",
        "content_type",
        "file_size",
        "tenant",
        "created_at",
    )
    search_fields = ("original_filename",)
    readonly_fields = (
        "id",
        "original_filename",
        "content_type",
        "file_size",
        "created_at",
        "updated_at",
        "tenant",
    )


@admin.register(MessageReadStatus)
class MessageReadStatusAdmin(admin.ModelAdmin):
    list_display = ("message", "user", "is_read", "read_at", "tenant")
    list_filter = ("is_read",)
    search_fields = ("user__email",)
    readonly_fields = (
        "id",
        "message",
        "user",
        "read_at",
        "created_at",
        "updated_at",
        "tenant",
    )
