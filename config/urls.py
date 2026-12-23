"""Root URL configuration.

Groups:
  * /admin/            Django admin
  * /health/           liveness & readiness probes
  * /api/schema|docs/  OpenAPI schema + Swagger UI + ReDoc
  * /api/<version>/    versioned REST API (v1)
  * /*                 React SPA (when frontend/dist has been built)
"""

import os

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.core.exceptions import SuspiciousOperation
from django.http import FileResponse, Http404
from django.urls import include, path, re_path
from django.utils._os import safe_join
from django.views.static import serve as static_serve
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from rest_framework.permissions import AllowAny

SPA_DIST = settings.BASE_DIR / "frontend" / "dist"


def spa_view(request, path=""):
    """Serve the built React SPA: real files when they exist, else index.html."""
    if path:
        try:
            candidate = safe_join(str(SPA_DIST), path)
        except SuspiciousOperation:
            raise Http404
        if candidate and os.path.isfile(candidate):
            return static_serve(request, path, document_root=str(SPA_DIST))
    index = SPA_DIST / "index.html"
    if not index.exists():
        raise Http404("Frontend build not found. Run `npm run build` in frontend/.")
    return FileResponse(index.open("rb"), content_type="text/html")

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

# SPA catch-all — only when the frontend has been built. Excludes API,
# admin, health, static and media prefixes so those keep working.
if (SPA_DIST / "index.html").exists():
    urlpatterns += [
        re_path(
            r"^(?!api/|admin/|static/|media/|health/)(?P<path>.*)$",
            spa_view,
            name="spa",
        )
    ]
