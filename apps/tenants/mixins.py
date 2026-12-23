"""DRF view composition for tenant-scoped endpoints.

``TenantScopedViewMixin`` binds the caller's tenant **after** DRF has
authenticated the request and **before** permissions/throttles are checked, so
downstream managers, services and permission classes all see a consistent
tenant context.

Ordering note: DRF's ``APIView.initial`` calls ``perform_authentication`` →
``check_permissions`` → ``check_throttles``. By overriding
``perform_authentication`` we guarantee ``request.user`` is populated first,
then resolve the tenant, then let permission checks run against it.
"""

from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated

from .context import TenantAccessDenied, set_current_tenant
from .db import set_db_tenant
from .permissions import IsTenantMember
from .selectors import get_active_membership
from .services import resolve_tenant_for_user


class TenantScopedViewMixin:
    """Resolve and bind the caller's tenant for the request lifecycle."""

    #: Header that may *select* among the caller's own tenants (never grants).
    tenant_header = "X-Tenant-Id"
    #: Query-string fallback for the same selection.
    tenant_query_param = "tenant"

    def perform_authentication(self, request):
        super().perform_authentication(request)
        self._bind_tenant_context(request)

    def get_requested_tenant_reference(self, request):
        """Return the client-supplied tenant reference, if any.

        This value is only ever used to pick one of the caller's existing
        memberships — see ``services.resolve_tenant_for_user``.
        """
        reference = request.headers.get(self.tenant_header)
        if not reference:
            reference = request.query_params.get(self.tenant_query_param)
        return reference.strip() if reference else None

    def _bind_tenant_context(self, request):
        request.tenant = None
        request.membership = None
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return
        reference = self.get_requested_tenant_reference(request)
        try:
            tenant = resolve_tenant_for_user(user, requested_tenant_reference=reference)
        except TenantAccessDenied as exc:
            raise PermissionDenied(detail=str(exc))
        if tenant is None:
            return
        request.tenant = tenant
        request.membership = get_active_membership(user, tenant)
        set_current_tenant(tenant)
        set_db_tenant(tenant.pk)


class TenantScopedModelViewSet(TenantScopedViewMixin, viewsets.ModelViewSet):
    """Base viewset for tenant-scoped CRUD resources.

    The queryset is whatever the concrete view passes in; because tenant-scoped
    models use ``TenantManager`` it is auto-filtered to ``request.tenant``.
    """

    permission_classes = [IsAuthenticated, IsTenantMember]
