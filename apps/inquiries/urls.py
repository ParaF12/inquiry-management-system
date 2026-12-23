"""URL routes for the inquiries context (mounted under /api/<version>/)."""

from rest_framework.routers import DefaultRouter

from .views import (
    InquiryCategoryViewSet,
    InquiryPriorityViewSet,
    InquiryViewSet,
)

app_name = "inquiries"

router = DefaultRouter()
router.register("inquiries", InquiryViewSet, basename="inquiry")
router.register(
    "inquiry-categories", InquiryCategoryViewSet, basename="inquiry-category"
)
router.register(
    "inquiry-priorities", InquiryPriorityViewSet, basename="inquiry-priority"
)

urlpatterns = router.urls
