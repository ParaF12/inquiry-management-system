"""URL routes for the SLA context (mounted under ``/api/<version>/sla/``).

Configuration collections are exposed via a router; the report is a plain view.
The explicit ``sla/`` prefix keeps these routes from shadowing any other
context's collection.
"""

from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    BusinessHoursViewSet,
    EscalationRuleViewSet,
    HolidayCalendarViewSet,
    SLAInstanceViewSet,
    SLAPolicyViewSet,
    SLAReportView,
)

app_name = "sla"

router = DefaultRouter()
router.register("business-hours", BusinessHoursViewSet, basename="business-hours")
router.register(
    "holiday-calendars", HolidayCalendarViewSet, basename="holiday-calendar"
)
router.register("policies", SLAPolicyViewSet, basename="sla-policy")
router.register(
    "escalation-rules", EscalationRuleViewSet, basename="escalation-rule"
)
router.register("instances", SLAInstanceViewSet, basename="sla-instance")

urlpatterns = [
    path("report/", SLAReportView.as_view(), name="report"),
] + router.urls
