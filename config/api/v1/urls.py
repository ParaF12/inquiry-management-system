"""Version 1 API routing.

Each bounded-context app registers its own router/urls here as phases progress.
"""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

app_name = "v1"

router = DefaultRouter()

# --- Bounded-context endpoints (business modules added in later phases) ---
urlpatterns = [
    path("auth/", include("apps.accounts.urls")),
    path("", include("apps.accounts.user_urls")),  # /users/, /users/{id}/…
    path("", include("apps.rbac.urls")),  # /roles/, /permissions/
    path("", include("apps.tenants.urls")),  # /tenants/, /departments/, /memberships/
    path("", include("apps.customers.urls")),  # /companies/, /customers/
    # /inquiries/, /inquiry-categories/, /inquiry-priorities/
    path("", include("apps.inquiries.urls")),
    # /inquiries/{id}/messages/, /inquiries/{id}/attachments/…
    path("", include("apps.communications.urls")),
    # /notifications/, /notification-deliveries/
    path("", include("apps.notifications.urls")),
    # /agent-profiles/, /agent-skills/, /inquiries/{id}/assign/…
    path("", include("apps.routing.urls")),
    # /sla/business-hours/, /sla/policies/, /sla/instances/, /sla/report/…
    path("sla/", include("apps.sla.urls")),
    # path("workflows/", include("apps.workflows.urls")),
    # path("notifications/", include("apps.notifications.urls")),
    path("reports/", include("apps.reporting.urls")),
    path("", include("apps.audit.urls")),  # /audit-logs/
    path("", include(router.urls)),
]
