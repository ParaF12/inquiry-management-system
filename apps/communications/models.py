"""Conversation models for the ``communications`` bounded context.

An inquiry owns an ordered *conversation* of :class:`InquiryMessage` rows. A
message is one of three types — a **customer** message, an **agent reply**, or
an **internal note**. The single most important rule of this module:

    **Internal notes must never be visible to a customer.**

That rule is expressed as data (``MessageType`` / ``is_internal``) and enforced
in three places — the selector (query-level), the serializer (request-level) and
the service layer (business rule) — never in the view.

Attachments hang off a message (:class:`InquiryAttachment`) and read/unread state
is tracked per recipient (:class:`MessageReadStatus`). Every record is
tenant-scoped via :class:`~apps.tenants.models.TenantScopedModel`.
"""

import uuid
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, UniqueConstraint

from apps.tenants.models import TenantScopedModel

# ---------------------------------------------------------------------------
# Attachment upload policy (secure file upload validation)
# ---------------------------------------------------------------------------
#: Maximum accepted attachment size (bytes). Larger uploads are rejected before
#: they are ever stored.
MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024  # 10 MiB

#: File extensions that may be uploaded (checked case-insensitively).
ALLOWED_ATTACHMENT_EXTENSIONS = frozenset(
    {
        "pdf",
        "png",
        "jpg",
        "jpeg",
        "gif",
        "webp",
        "txt",
        "csv",
        "log",
        "json",
        "xml",
        "md",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "zip",
    }
)

#: MIME content types aligned with ``ALLOWED_ATTACHMENT_EXTENSIONS``. A declared
#: content type that is not in this set is rejected (defence in depth).
ALLOWED_ATTACHMENT_CONTENT_TYPES = frozenset(
    {
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "text/plain",
        "text/csv",
        "text/x-log",
        "application/json",
        "application/xml",
        "text/xml",
        "text/markdown",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-powerpoint",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/zip",
        "application/x-zip-compressed",
        "application/octet-stream",
    }
)

#: Pre-computed ``".pdf"`` style suffixes for the path builder.
_ALLOWED_ATTACHMENT_SUFFIXES = frozenset("." + ext for ext in ALLOWED_ATTACHMENT_EXTENSIONS)

#: Maximum number of attachments allowed on a single message.
MAX_ATTACHMENTS_PER_MESSAGE = 10


def validate_attachment_file(value) -> None:
    """Validate an uploaded attachment (size, extension and content type).

    Raises :class:`~django.core.exceptions.ValidationError` so that a bad upload
    surfaces as a clean ``400`` rather than a database or storage error.
    """
    size = getattr(value, "size", None)
    if size is not None and size > MAX_ATTACHMENT_SIZE:
        raise ValidationError(
            f"Attachment exceeds the maximum size of "
            f"{MAX_ATTACHMENT_SIZE // (1024 * 1024)} MB."
        )
    if not size:
        raise ValidationError("Attachment file is empty.")

    name = getattr(value, "name", "") or ""
    extension = Path(name).suffix.lower().lstrip(".")
    if extension not in ALLOWED_ATTACHMENT_EXTENSIONS:
        raise ValidationError(
            "Unsupported attachment file type."
        )

    content_type = getattr(value, "content_type", None)
    if content_type and content_type not in ALLOWED_ATTACHMENT_CONTENT_TYPES:
        raise ValidationError("Unsupported attachment content type.")


def attachment_upload_path(instance, filename: str) -> str:
    """Return a **safe** storage path for an attachment.

    The client-supplied filename is never used in the path (it could carry path
    traversal or an executable extension); only a whitelisted suffix is kept and
    the file is namespaced by tenant and inquiry so uploads can never collide or
    escape their tenant directory.
    """
    tenant_id = getattr(instance, "tenant_id", None) or "unscoped"
    message = getattr(instance, "message", None)
    inquiry_id = getattr(message, "inquiry_id", None) or "unknown"
    suffix = Path(filename or "").suffix.lower()
    if suffix not in _ALLOWED_ATTACHMENT_SUFFIXES:
        suffix = ""
    return f"attachments/{tenant_id}/{inquiry_id}/{uuid.uuid4().hex}{suffix}"


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------
class MessageType(models.TextChoices):
    """The kinds of message a conversation can contain."""

    CUSTOMER = "customer", "Customer Message"
    AGENT_REPLY = "agent_reply", "Agent Reply"
    INTERNAL = "internal", "Internal Note"


class InquiryMessage(TenantScopedModel):
    """A single message in an inquiry's conversation (tenant-scoped)."""

    message_type = models.CharField(
        max_length=16,
        choices=MessageType.choices,
        default=MessageType.CUSTOMER,
        db_index=True,
        help_text="Type of message - controls visibility.",
    )
    content = models.TextField(help_text="Message content (plain text).")
    is_internal = models.BooleanField(
        blank=True,
        null=True,
        db_index=True,
        help_text="Internal notes are never visible to customers.",
    )
    inquiry = models.ForeignKey(
        "inquiries.Inquiry",
        on_delete=models.CASCADE,
        related_name="messages",
        help_text="The inquiry this message belongs to.",
    )
    sender = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_messages",
        help_text="The user who sent this message.",
    )

    class Meta:
        ordering = ("created_at",)
        verbose_name = "Inquiry message"
        verbose_name_plural = "Inquiry messages"
        indexes = [
            models.Index(
                fields=["tenant", "inquiry", "created_at"],
                name="msg_tenant_inq_created_idx",
            ),
            models.Index(
                fields=["tenant", "inquiry", "message_type"],
                name="msg_tenant_inq_type_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_message_type_display()} on {self.inquiry_id}"

    @property
    def is_visible_to_customers(self) -> bool:
        """False for internal notes — the security invariant of this module."""
        return (
            self.message_type != MessageType.INTERNAL and not self.is_internal
        )


class InquiryAttachment(TenantScopedModel):
    """A file uploaded against a message (tenant-scoped)."""

    file = models.FileField(
        upload_to=attachment_upload_path,
        validators=[validate_attachment_file],
        help_text="The uploaded file.",
    )
    original_filename = models.CharField(
        max_length=255,
        help_text="Original filename provided by the uploader.",
    )
    file_size = models.PositiveIntegerField(help_text="File size in bytes.")
    content_type = models.CharField(
        max_length=100, blank=True, help_text="MIME content type of the file."
    )
    message = models.ForeignKey(
        InquiryMessage,
        on_delete=models.CASCADE,
        related_name="attachments",
        help_text="The message this attachment belongs to.",
    )

    class Meta:
        ordering = ("created_at",)
        verbose_name = "Inquiry attachment"
        verbose_name_plural = "Inquiry attachments"
        indexes = [
            models.Index(
                fields=["tenant", "message"], name="att_tenant_msg_idx"
            ),
        ]

    def __str__(self) -> str:
        return self.original_filename


class MessageReadStatus(TenantScopedModel):
    """Per-user read/unread state for a single message (tenant-scoped)."""

    is_read = models.BooleanField(
        default=False,
        db_index=True,
        help_text="True if the user has read this message.",
    )
    read_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Timestamp when the message was marked as read.",
    )
    message = models.ForeignKey(
        InquiryMessage,
        on_delete=models.CASCADE,
        related_name="read_statuses",
        help_text="The message this status is for.",
    )
    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="message_read_statuses",
        help_text="The user whose read status this is.",
    )

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "Message read status"
        verbose_name_plural = "Message read statuses"
        indexes = [
            models.Index(
                fields=["tenant", "user", "is_read"],
                name="read_tenant_user_read_idx",
            ),
            models.Index(
                fields=["tenant", "message", "is_read"],
                name="read_tenant_msg_read_idx",
            ),
        ]
        constraints = [
            UniqueConstraint(
                fields=["tenant", "message", "user"],
                condition=Q(deleted_at__isnull=True),
                name="uniq_active_read_status_per_msg_user",
            ),
        ]

    def __str__(self) -> str:
        state = "read" if self.is_read else "unread"
        return f"{self.user_id}: {state}"
