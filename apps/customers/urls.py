"""URL routes for the customers context (mounted under /api/<version>/)."""

from rest_framework.routers import DefaultRouter

from .views import CompanyViewSet, CustomerViewSet

app_name = "customers"

router = DefaultRouter()
router.register("companies", CompanyViewSet, basename="company")
router.register("customers", CustomerViewSet, basename="customer")

urlpatterns = router.urls
