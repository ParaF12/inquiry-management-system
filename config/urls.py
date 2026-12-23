"""Root URL configuration.

Groups:
  * /admin/            Django admin
  * /health/           liveness & readiness probes
  * /api/schema|docs/  OpenAPI schema + Swagger UI + ReDoc
  * /api/<version>/    versioned REST API (v1)
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from rest_framework.permissions import AllowAny

urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", include("common.urls")),
    # API documentation (public).
    path(
        "api/schema/",
        SpectacularAPIView.as_view(permission_classes=[AllowAny]),
        name="schema",
    ),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(
            url_name="schema", permission_classes=[AllowAny]
        ),
        name="swagger-ui",
    ),
    path(
        "api/redoc/",
        SpectacularRedocView.as_view(
            url_name="schema", permission_classes=[AllowAny]
        ),
        name="redoc",
    ),
    # Versioned API. The <version> group is consumed by DRF URLPathVersioning.
    re_path(r"^api/(?P<version>v\d+)/", include("config.api.v1.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
