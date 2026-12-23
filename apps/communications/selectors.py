"""Read/query helpers for the communications context (no business logic).

Visibility rules live here. The security invariant — *customers never see
internal notes* — is applied at the query level so an internal message (and its
attachments) is invisible to a customer even by primary key.
"""

from typing import Optional

from django.db.models import Count, Q, QuerySet

from apps.inquiries.models import Inquiry
from apps.inquiries.selectors import can_view_all_inquiries

from .models import InquiryAttachment, InquiryMessage, MessageReadStatus, MessageType


def can_view_internal(user) -> bool:
    """True when ``user`` is staff *within the resolved tenant* (or a superuser).

    Staff may read and author internal notes; everyone else (in particular a
    Customer) may not. Reuses the inquiry visibility rule so both bounded
    contexts share one definition of "staff".
    """
    return can_view_all_inquiries(user)


def _base_queryset(inquiry: Inquiry) -> QuerySet:
    return (
        InquiryMessage.objects.alive()
        .filter(tenant=inquiry.tenant_id, inquiry=inquiry)
        .select_related("sender")
        .prefetch_related("attachments")
        .annotate(
            read_count=Count(
                "read_statuses", filter=Q(read_statuses__is_read=True)
            )
        )
        .order_by("created_at")
    )


def list_messages(inquiry: Inquiry, *, user=None) -> QuerySet:
    """Messages in ``inquiry``'s conversation visible to ``user``.

    Internal notes (and their attachments) are excluded unless the caller is
    staff — the single most important guarantee of this module.
    """
    queryset = _base_queryset(inquiry)
    if not can_view_internal(user):
        queryset = queryset.filter(is_internal=False).exclude(
            message_type=MessageType.INTERNAL
        )
    return queryset


def get_message(
    inquiry: Inquiry, message_id, *, user=None
) -> Optional[InquiryMessage]:
    """A single message, or ``None`` when missing/not visible to ``user``."""
    if not message_id:
        return None
    return list_messages(inquiry, user=user).filter(pk=message_id).first()


def list_attachments(message: InquiryMessage) -> QuerySet:
    """Attachments of an already-authorized ``message``."""
    return (
        InquiryAttachment.objects.alive()
        .filter(tenant_id=message.tenant_id, message=message)
        .order_by("created_at")
    )


def get_attachment(
    inquiry: Inquiry, attachment_id, *, user=None
) -> Optional[InquiryAttachment]:
    """An attachment reachable only through a message visible to ``user``.

    An attachment of an internal message is therefore invisible to customers.
    """
    if not attachment_id:
        return None
    visible_message_ids = list_messages(inquiry, user=user).values_list(
        "pk", flat=True
    )
    return (
        InquiryAttachment.objects.alive()
        .filter(
            tenant_id=inquiry.tenant_id,
            pk=attachment_id,
            message_id__in=visible_message_ids,
        )
        .select_related("message")
        .first()
    )


def read_status_map(user, messages) -> dict:
    """Map ``message_id → is_read`` for ``user`` over ``messages``."""
    if user is None or not getattr(user, "is_authenticated", False):
        return {}
    if hasattr(messages, "values_list"):
        message_ids = list(messages.values_list("pk", flat=True))
    else:
        message_ids = [getattr(item, "pk", item) for item in messages]
    if not message_ids:
        return {}
    rows = (
        MessageReadStatus.all_objects.alive()
        .filter(user=user, message_id__in=message_ids)
        .values_list("message_id", "is_read")
    )
    return dict(rows)


def unread_count(inquiry: Inquiry, *, user=None) -> int:
    """Number of messages visible to ``user`` that they have not read."""
    visible = list_messages(inquiry, user=user)
    read_ids = (
        MessageReadStatus.all_objects.alive()
        .filter(user=user, message__in=visible, is_read=True)
        .values_list("message_id", flat=True)
    )
    return visible.exclude(pk__in=read_ids).count()
