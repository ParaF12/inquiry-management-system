"""Tenant context middleware.

Guarantees a clean tenant context around every request. The context variable
lives on the thread/async-task, so without this cleanup a reused worker thread
could leak one request's tenant into the next.

The middleware does **not** resolve the tenant itself: JWT authentication only
runs later, inside the DRF view, so resolution happens there via
:class:`~apps.tenants.mixins.TenantScopedViewMixin`. This middleware only
ensures the context starts and ends empty.
"""

from .context import clear_current_tenant
from .db import reset_db_tenant


class TenantContextMiddleware:
    """Clear the tenant context before and after each request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        clear_current_tenant()
        try:
            return self.get_response(request)
        finally:
            clear_current_tenant()
            reset_db_tenant()
