"""Administrative user routes (mounted under /api/<version>/users/)."""

from rest_framework.routers import DefaultRouter

from .views import UserViewSet

app_name = "users"

router = DefaultRouter()
router.register("users", UserViewSet, basename="user")

urlpatterns = router.urls
