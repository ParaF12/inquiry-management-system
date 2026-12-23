"""URL routes for the RBAC context (mounted under /api/<version>/)."""

from rest_framework.routers import DefaultRouter

from .views import PermissionViewSet, RoleViewSet

app_name = "rbac"

router = DefaultRouter()
router.register("roles", RoleViewSet, basename="role")
router.register("permissions", PermissionViewSet, basename="permission")

urlpatterns = router.urls
