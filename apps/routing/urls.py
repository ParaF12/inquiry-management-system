"""URL routes for the routing context (mounted under /api/<version>/).

Agent configuration is exposed as three tenant-scoped collections via a router;
assignment actions are nested under an inquiry and declared explicitly (they own
no top-level collection). The more specific ``inquiries/{pk}/assign/`` paths
never shadow the inquiry detail route.
"""

from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    AgentAvailabilityViewSet,
    AgentProfileViewSet,
    AgentSkillViewSet,
    InquiryAssignmentHistoryView,
    InquiryAssignView,
    InquiryReassignView,
)

app_name = "routing"

router = DefaultRouter()
router.register("agent-profiles", AgentProfileViewSet, basename="agent-profile")
router.register("agent-skills", AgentSkillViewSet, basename="agent-skill")
router.register(
    "agent-availability", AgentAvailabilityViewSet, basename="agent-availability"
)

urlpatterns = [
    path(
        "inquiries/<uuid:inquiry_id>/assign/",
        InquiryAssignView.as_view(),
        name="inquiry-assign",
    ),
    path(
        "inquiries/<uuid:inquiry_id>/reassign/",
        InquiryReassignView.as_view(),
        name="inquiry-reassign",
    ),
    path(
        "inquiries/<uuid:inquiry_id>/assignment-history/",
        InquiryAssignmentHistoryView.as_view(),
        name="inquiry-assignment-history",
    ),
] + router.urls
