"""Reporting API routes (mounted under ``/api/v1/reports/``)."""

from django.urls import path

from . import views

app_name = "reporting"

urlpatterns = [
    path("overview/", views.ReportOverviewView.as_view(), name="report-overview"),
    path("inquiries/", views.ReportInquiriesView.as_view(), name="report-inquiries"),
    path(
        "agent-workload/",
        views.ReportAgentWorkloadView.as_view(),
        name="report-agent-workload",
    ),
    path(
        "department-performance/",
        views.ReportDepartmentPerformanceView.as_view(),
        name="report-department-performance",
    ),
    path("sla/", views.ReportSLAView.as_view(), name="report-sla"),
]
