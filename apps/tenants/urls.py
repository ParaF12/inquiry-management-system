"""URL routes for the tenants context (mounted under /api/<version>/).

Registers:
  * /tenants/      — platform administration + ``current`` / ``config`` actions
  * /departments/  — tenant-scoped departments
  * /memberships/  — tenant-scoped membership directory
"""

from rest_framework.routers import DefaultRouter

from .views import DepartmentViewSet, MembershipViewSet, TenantViewSet

app_name = "tenants"

router = DefaultRouter()
router.register("tenants", TenantViewSet, basename="tenant")
router.register("departments", DepartmentViewSet, basename="department")
router.register("memberships", MembershipViewSet, basename="membership")

urlpatterns = router.urls
