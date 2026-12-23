"""Health-check endpoints.

``/health/live``  – process liveness (no external dependencies).
``/health/ready`` – readiness: verifies database and cache connectivity.
"""

from django.core.cache import cache
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@require_GET
@never_cache
def liveness(request: HttpRequest) -> JsonResponse:
    """Liveness probe: the process is up and able to serve requests."""
    return JsonResponse({"status": "ok", "service": "ims-api"})


@require_GET
@never_cache
def readiness(request: HttpRequest) -> JsonResponse:
    """Readiness probe: checks downstream dependencies before accepting traffic."""
    checks = {}
    healthy = True

    # Database connectivity.
    try:
        connection.ensure_connection()
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - report any failure transparently
        checks["database"] = f"error: {exc}"
        healthy = False

    # Cache read/write round-trip.
    try:
        cache.set("health:ready", "1", timeout=5)
        if cache.get("health:ready") == "1":
            checks["cache"] = "ok"
        else:
            checks["cache"] = "error: cache round-trip failed"
            healthy = False
    except Exception as exc:  # noqa: BLE001
        checks["cache"] = f"error: {exc}"
        healthy = False

    payload = {"status": "ok" if healthy else "degraded", "checks": checks}
    return JsonResponse(payload, status=200 if healthy else 503)
