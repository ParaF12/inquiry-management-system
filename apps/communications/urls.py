"""URL routes for the communications context.

The endpoints are **nested under an inquiry** (``/inquiries/{id}/…``), so the
routes are declared explicitly rather than with a router — this app owns no
top-level collection. The paths are mounted at the API root alongside
``apps.inquiries.urls``; because the inquiry detail route matches exactly
``inquiries/{pk}/``, the more specific ``inquiries/{pk}/messages/`` and
``inquiries/{pk}/attachments/…`` below never shadow it.
"""

from django.urls import path

from .views import (
    InquiryAttachmentCreateView,
    InquiryAttachmentDownloadView,
    InquiryMessageListCreateView,
    InquiryMessageReadView,
)

app_name = "communications"

urlpatterns = [
    path(
        "inquiries/<uuid:inquiry_id>/messages/",
        InquiryMessageListCreateView.as_view(),
        name="message-list-create",
    ),
    path(
        "inquiries/<uuid:inquiry_id>/messages/read/",
        InquiryMessageReadView.as_view(),
        name="message-read",
    ),
    path(
        "inquiries/<uuid:inquiry_id>/attachments/",
        InquiryAttachmentCreateView.as_view(),
        name="attachment-create",
    ),
    path(
        "inquiries/<uuid:inquiry_id>/attachments/<uuid:attachment_id>/download/",
        InquiryAttachmentDownloadView.as_view(),
        name="attachment-download",
    ),
]
