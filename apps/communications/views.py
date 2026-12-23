"""Communications API views (tenant-scoped, nested under an inquiry).

Endpoints:

* ``GET/POST /inquiries/{id}/messages/``   — read / post conversation messages.
* ``POST     /inquiries/{id}/messages/read/`` — mark the conversation read.
* ``POST     /inquiries/{id}/attachments/`` — upload an attachment to a message.
* ``GET /inquiries/{id}/attachments/{attachment_id}/download/`` — authorized file download.

Authorization is deny-by-default and layered: every endpoint requires an active
tenant membership; the parent inquiry is resolved through the visibility-aware
inquiry selector (so a customer can only reach their own inquiries, and a
foreign tenant gets a ``404``). Internal notes are filtered out of every
customer-visible response by the selector, and attachments are only reachable
through a message the caller is allowed to see.
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from django.http import FileResponse

from apps.inquiries import selectors as inquiry_selectors
from apps.tenants.mixins import TenantScopedViewMixin
from apps.tenants.permissions import IsTenantMember

from common.pagination import StandardResultsSetPagination

from . import selectors, services
from .serializers import (
    InquiryAttachmentCreateSerializer,
    InquiryAttachmentSerializer,
    InquiryMessageCreateSerializer,
    InquiryMessageSerializer,
)


def _safe_filename(name: str) -> str:
    """Strip characters that could break the Content-Disposition header."""
    cleaned = (name or "download").replace('"', "").replace("\\", "")
    cleaned = cleaned.replace("\r", "").replace("\n", "").strip()
    return cleaned or "download"


class InquiryScopedViewMixin(TenantScopedViewMixin):
    """Resolve the bound tenant, then the (visible) parent inquiry."""

    permission_classes = [IsAuthenticated, IsTenantMember]

    def get_inquiry(self, inquiry_id):
        inquiry = inquiry_selectors.get_inquiry(
            inquiry_id, user=self.request.user
        )
        if inquiry is None:
            # 404 (never 403) so a foreign/owned-by-someone-else inquiry does
            # not leak its existence.
            raise NotFound("Inquiry not found.")
        return inquiry


@extend_schema(tags=["communications"])
class InquiryMessageListCreateView(InquiryScopedViewMixin, generics.GenericAPIView):
    """List and post messages on an inquiry's conversation."""

    pagination_class = StandardResultsSetPagination

    def get_serializer_class(self):
        if self.request.method == "POST":
            return InquiryMessageCreateSerializer
        return InquiryMessageSerializer

    def _message_context(self, inquiry, items):
        return {
            "request": self.request,
            "inquiry": inquiry,
            "read_status_map": selectors.read_status_map(self.request.user, items),
        }

    def get(self, request, inquiry_id, **kwargs):
        inquiry = self.get_inquiry(inquiry_id)
        queryset = selectors.list_messages(inquiry, user=request.user)
        page = self.paginate_queryset(queryset)
        items = page if page is not None else queryset
        serializer = InquiryMessageSerializer(
            items, many=True, context=self._message_context(inquiry, items)
        )
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    def post(self, request, inquiry_id, **kwargs):
        inquiry = self.get_inquiry(inquiry_id)
        serializer = self.get_serializer(
            data=request.data,
            context={"request": request, "inquiry": inquiry},
        )
        serializer.is_valid(raise_exception=True)
        try:
            message = serializer.save()
        except services.MessagePermissionError as exc:
            raise PermissionDenied(detail=str(exc))
        output = InquiryMessageSerializer(
            message,
            context={
                "request": request,
                "inquiry": inquiry,
                "read_status_map": {},
            },
        )
        return Response(output.data, status=status.HTTP_201_CREATED)


@extend_schema(
    request=None,
    responses={200: None},
    tags=["communications"],
)
class InquiryMessageReadView(InquiryScopedViewMixin, generics.GenericAPIView):
    """Mark every message visible to the caller as read."""

    def post(self, request, inquiry_id, **kwargs):
        inquiry = self.get_inquiry(inquiry_id)
        changed = services.mark_conversation_read(inquiry, request.user)
        return Response(
            {
                "marked_read": changed,
                "unread_count": selectors.unread_count(
                    inquiry, user=request.user
                ),
            }
        )


@extend_schema(tags=["communications"])
class InquiryAttachmentCreateView(InquiryScopedViewMixin, generics.GenericAPIView):
    """Upload an attachment onto a message within the inquiry."""

    serializer_class = InquiryAttachmentCreateSerializer

    def post(self, request, inquiry_id, **kwargs):
        inquiry = self.get_inquiry(inquiry_id)
        serializer = self.get_serializer(
            data=request.data,
            context={"request": request, "inquiry": inquiry},
        )
        serializer.is_valid(raise_exception=True)
        try:
            attachment = serializer.save()
        except services.AttachmentLimitExceeded as exc:
            raise ValidationError({"file": str(exc)})
        output = InquiryAttachmentSerializer(
            attachment, context={"request": request, "inquiry": inquiry}
        )
        return Response(output.data, status=status.HTTP_201_CREATED)


@extend_schema(
    responses={(200, "application/octet-stream"): OpenApiTypes.BINARY},
    tags=["communications"],
)
class InquiryAttachmentDownloadView(InquiryScopedViewMixin, generics.GenericAPIView):
    """Stream an attachment's bytes — authorized on every request."""

    # Present only to satisfy schema generation; the response is a file stream.
    serializer_class = InquiryAttachmentSerializer

    def get(self, request, inquiry_id, attachment_id, **kwargs):
        inquiry = self.get_inquiry(inquiry_id)
        attachment = selectors.get_attachment(
            inquiry, attachment_id, user=request.user
        )
        if attachment is None:
            raise NotFound("Attachment not found.")
        response = FileResponse(
            attachment.file.open("rb"),
            content_type=attachment.content_type or "application/octet-stream",
        )
        response["Content-Disposition"] = (
            f'attachment; filename="{_safe_filename(attachment.original_filename)}"'
        )
        return response
