"""Centralised DRF exception handling.

Transforms every error response into an RFC 7807 (problem-details) payload so
clients receive a single, predictable error envelope:

    {
        "type": "...",
        "title": "Validation failed",
        "status": 400,
        "detail": "...",
        "instance": "/api/v1/tickets",
        "errors": [{"field": "priority", "code": "...", "message": "..."}],
        "trace_id": "..."
    }
"""

from typing import Any, Dict, List, Optional

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

STATUS_TITLES = {
    status.HTTP_400_BAD_REQUEST: "Bad Request",
    status.HTTP_401_UNAUTHORIZED: "Unauthorized",
    status.HTTP_403_FORBIDDEN: "Forbidden",
    status.HTTP_404_NOT_FOUND: "Not Found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "Method Not Allowed",
    status.HTTP_409_CONFLICT: "Conflict",
    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: "Unsupported Media Type",
    status.HTTP_422_UNPROCESSABLE_ENTITY: "Unprocessable Entity",
    status.HTTP_429_TOO_MANY_REQUESTS: "Too Many Requests",
    status.HTTP_500_INTERNAL_SERVER_ERROR: "Internal Server Error",
}


def _flatten_message(value: Any) -> str:
    """Reduce arbitrary DRF error values to a single readable string."""
    if isinstance(value, (list, tuple)):
        return "; ".join(_flatten_message(item) for item in value)
    if isinstance(value, dict):
        return "; ".join(
            f"{key}: {_flatten_message(item)}" for key, item in value.items()
        )
    return str(value)


def _build_errors(detail: Any) -> List[Dict[str, Optional[str]]]:
    """Normalise DRF error structures into a flat list of field errors."""
    if isinstance(detail, dict):
        return [
            {
                "field": key,
                "code": None,
                "message": _flatten_message(value),
            }
            for key, value in detail.items()
        ]
    if isinstance(detail, (list, tuple)):
        return [{"field": None, "code": None, "message": _flatten_message(detail)}]
    return [{"field": None, "code": None, "message": str(detail)}]


def problem_details_exception_handler(exc: Exception, context: Dict[str, Any]):
    """DRF ``EXCEPTION_HANDLER`` producing RFC 7807 responses."""
    response = drf_exception_handler(exc, context)

    # Unhandled exceptions (response is None) are left to Django's 500 handler.
    if response is None:
        return None

    status_code = response.status_code
    data = response.data

    # Extract a human-readable detail message.
    if isinstance(data, dict) and "detail" in data:
        detail = str(data["detail"])
        errors: List[Dict[str, Optional[str]]] = []
    else:
        detail = (
            "Validation failed."
            if status_code == status.HTTP_400_BAD_REQUEST
            else STATUS_TITLES.get(status_code, "Error")
        )
        errors = _build_errors(data)

    request = context.get("request")
    trace_id = getattr(request, "trace_id", None) if request else None

    payload = {
        "type": f"https://ims.example.com/errors/{status_code}",
        "title": STATUS_TITLES.get(status_code, "Error"),
        "status": status_code,
        "detail": detail,
        "instance": request.path if request else None,
        "errors": errors,
        "trace_id": trace_id,
    }

    # Preserve protocol-relevant headers (e.g. WWW-Authenticate, Retry-After).
    headers = dict(getattr(response, "headers", {}) or {})
    return Response(payload, status=status_code, headers=headers)
