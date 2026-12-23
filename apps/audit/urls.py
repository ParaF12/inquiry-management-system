"""URL routes for the audit context (mounted under /api/<version>/)."""

from django.urls import path

from .views import AuditLogListView

app_name = "audit"

urlpatterns = [
    path("audit-logs/", AuditLogListView.as_view(), name="audit-log-list"),
]
