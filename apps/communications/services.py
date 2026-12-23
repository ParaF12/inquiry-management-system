"""Use-case services for the communications context.

All business rules live here — message-type authorization, the internal-note
invariant, and attachment intake — never in the views. Writes are wrapped in
:func:`django.db.transaction.atomic` so a message and the inquiry's
``updated_at`` bump commit together.
"""

from typing import Iterable, Optional

from django.db import transaction
from django.utils import timezone

from apps.inquiries.models import Inquiry

from . import selectors
from .models import (
    MAX_ATTACHMENTS_PER_MESSAGE,
    InquiryAttachment,
    InquiryMessage,
    MessageReadStatus,
    MessageType,
    validate_attachment_file,
)


class MessageError(Exception):
    """Base class for communications domain errors."""


class MessagePermissionError(MessageError, PermissionError):
    """Raised when the sender is not allowed to post the requested message."""


class AttachmentLimitExceeded(MessageError):
    """Raised when a message already carries the maximum number of attachments."""


def _actor_id(actor):
    """Return a user id when ``actor`` is an authenticated user, else ``None``."""
    if actor is None or not getattr(actor, "is_authenticated", False):
        return None
    return actor.pk


def _resolve_message_type(user, message_type: Optional[str], is_internal: bool) -> str:
    """Decide the effective message type from the request and the sender's role.

    Customers may only post ``customer`` messages; staff (Support Agent or
    above) may post ``agent_reply`` and — only when explicitly requested —
    ``internal`` notes.
    """
    is_staff = selectors.can_view_internal(user)

    if is_internal or message_type == MessageType.INTERNAL:
        if not is_staff:
            raise MessagePermissionError("Only staff may post internal notes.")
        return MessageType.INTERNAL

    if message_type == MessageType.AGENT_REPLY:
        if not is_staff:
            raise MessagePermissionError("Only staff may post agent replies.")
        return MessageType.AGENT_REPLY

    if message_type in (None, "", MessageType.CUSTOMER):
        return MessageType.AGENT_REPLY if is_staff else MessageType.CUSTOMER

    raise MessagePermissionError("Unsupported message type.")


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------
@transaction.atomic
def post_message(
    *,
    inquiry: Inquiry,
    sender,
    content: str,
    message_type: Optional[str] = None,
    is_internal: bool = False,
    actor=None,
) -> InquiryMessage:
    """Create a message on ``inquiry``'s conversation.

    The message type is derived from the sender's role, not trusted from the
    client: a customer can never author an internal note or an agent reply.
    """
    resolved_type = _resolve_message_type(sender, message_type, is_internal)
    message = InquiryMessage(
        tenant_id=inquiry.tenant_id,
        inquiry=inquiry,
        sender_id=_actor_id(sender if sender is not None else actor),
        content=content,
        message_type=resolved_type,
        is_internal=(resolved_type == MessageType.INTERNAL),
    )
    message.save()
    # A new message makes the inquiry "active" again.
    inquiry.save(update_fields=["updated_at"])
    return message


# ---------------------------------------------------------------------------
# Attachments
# ---------------------------------------------------------------------------
@transaction.atomic
def create_attachment(
    *, message: InquiryMessage, uploaded_file, uploader=None
) -> InquiryAttachment:
    """Validate and store an attachment on ``message``.

    ``validate_attachment_file`` enforces the size and type policy; the storage
    path is generated server-side (:func:`~apps.communications.models.attachment_upload_path`)
    so the client filename never reaches the filesystem.
    """
    validate_attachment_file(uploaded_file)
    if selectors.list_attachments(message).count() >= MAX_ATTACHMENTS_PER_MESSAGE:
        raise AttachmentLimitExceeded(
            f"A message may hold at most {MAX_ATTACHMENTS_PER_MESSAGE} attachments."
        )
    attachment = InquiryAttachment(
        tenant_id=message.tenant_id,
        message=message,
        file=uploaded_file,
        original_filename=(getattr(uploaded_file, "name", "") or "file")[:255],
        file_size=getattr(uploaded_file, "size", 0) or 0,
        content_type=(getattr(uploaded_file, "content_type", "") or "")[:100],
    )
    attachment.save()
    return attachment


# ---------------------------------------------------------------------------
# Read / unread tracking
# ---------------------------------------------------------------------------
@transaction.atomic
def mark_conversation_read(
    inquiry: Inquiry, user, *, message_ids: Optional[Iterable] = None
) -> int:
    """Mark every message visible to ``user`` as read; return how many changed.

    Only messages the user is allowed to see are considered, so a customer
    never gains a read-status row for an internal note.
    """
    now = timezone.now()
    queryset = selectors.list_messages(inquiry, user=user)
    if message_ids is not None:
        queryset = queryset.filter(pk__in=list(message_ids))
    messages = list(queryset)

    existing = {
        status.message_id: status
        for status in MessageReadStatus.all_objects.alive().filter(
            tenant_id=inquiry.tenant_id,
            user=user,
            message_id__in=[message.pk for message in messages],
        )
    }

    changed = 0
    for message in messages:
        status = existing.get(message.pk)
        if status is None:
            MessageReadStatus.all_objects.create(
                tenant_id=inquiry.tenant_id,
                message=message,
                user=user,
                is_read=True,
                read_at=now,
            )
            changed += 1
        elif not status.is_read:
            status.is_read = True
            status.read_at = now
            status.save(update_fields=["is_read", "read_at", "updated_at"])
            changed += 1
    return changed
