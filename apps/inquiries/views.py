"""Inquiry API views (tenant-scoped).

* ``InquiryViewSet`` — the inquiry lifecycle (CRUD, search/filter/sort, status
  transitions via ``resolve`` / ``close``, and ``history``).
* ``InquiryCategoryViewSet`` / ``InquiryPriorityViewSet`` — tenant configuration.

Authorization is deny-by-default and layered: every endpoint requires an active
tenant membership; writes require Support Agent or above *within the tenant*;
destruction requires Manager or above. Visibility (staff see all, a Customer
sees only their own inquiries) is enforced by the queryset selector.
"""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response

from apps.tenants.mixins import TenantScopedModelViewSet
from apps.tenants.permissions import (
    IsTenantManagerOrAdmin,
    IsTenantMember,
    IsTenantSupportAgentOrAbove,
)

from . import selectors, services
from .serializers import (
    InquiryActionSerializer,
    InquiryCategorySerializer,
    InquiryCreateSerializer,
    InquiryPrioritySerializer,
    InquirySerializer,
    InquiryStatusHistorySerializer,
    InquiryUpdateSerializer,
)


@extend_schema_view(
    list=extend_schema(summary="List inquiries", tags=["inquiries"]),
    create=extend_schema(summary="Create an inquiry", tags=["inquiries"]),
    retrieve=extend_schema(summary="Retrieve an inquiry", tags=["inquiries"]),
    update=extend_schema(summary="Update an inquiry", tags=["inquiries"]),
    partial_update=extend_schema(
        summary="Partially update an inquiry", tags=["inquiries"]
    ),
    destroy=extend_schema(summary="Delete an inquiry", tags=["inquiries"]),
    resolve=extend_schema(
        request=InquiryActionSerializer,
        responses=InquirySerializer,
        summary="Resolve an inquiry",
        tags=["inquiries"],
    ),
    close=extend_schema(
        request=InquiryActionSerializer,
        responses=InquirySerializer,
        summary="Close an inquiry",
        tags=["inquiries"],
    ),
    history=extend_schema(
        responses=InquiryStatusHistorySerializer(many=True),
        summary="Inquiry status history",
        tags=["inquiries"],
    ),
)
class InquiryViewSet(TenantScopedModelViewSet):
    """Tenant-scoped inquiries (tickets)."""

    serializer_class = InquirySerializer
    search_fields = ("ticket_number", "subject", "description", "customer__name")
    filterset_fields = (
        "status",
        "priority",
        "category",
        "department",
        "assigned_agent",
        "customer",
    )
    ordering_fields = (
        "created_at",
        "updated_at",
        "ticket_number",
        "status",
        "priority__level",
    )

    def get_queryset(self):
        # Re-evaluated per request: tenant-auto-scoped + visibility-filtered.
        return selectors.list_inquiries(user=self.request.user)

    def get_serializer_class(self):
        if self.action == "create":
            return InquiryCreateSerializer
        if self.action in ("update", "partial_update"):
            return InquiryUpdateSerializer
        return InquirySerializer

    def get_permissions(self):
        base = [IsAuthenticated(), IsTenantMember()]
        if self.action in ("update", "partial_update", "resolve", "close"):
            return base + [IsTenantSupportAgentOrAbove()]
        if self.action == "destroy":
            return base + [IsTenantManagerOrAdmin()]
        return base

    # ------------------------------------------------------------------
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        inquiry = serializer.save()
        return Response(
            InquirySerializer(
                inquiry, context=self.get_serializer_context()
            ).data,
            status=status.HTTP_201_CREATED,
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        inquiry = self.get_object()
        serializer = self.get_serializer(
            inquiry, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)
        try:
            inquiry = serializer.save()
        except services.InvalidStatusTransition as exc:
            raise ValidationError({"status": str(exc)})
        return Response(
            InquirySerializer(
                inquiry, context=self.get_serializer_context()
            ).data
        )

    @action(detail=True, methods=["post"])
    def resolve(self, request, *args, **kwargs):
        inquiry = self.get_object()
        payload = InquiryActionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            services.resolve_inquiry(
                inquiry,
                actor=request.user,
                note=payload.validated_data["note"],
            )
        except services.InvalidStatusTransition as exc:
            raise ValidationError({"status": str(exc)})
        return Response(
            InquirySerializer(
                inquiry, context=self.get_serializer_context()
            ).data
        )

    @action(detail=True, methods=["post"])
    def close(self, request, *args, **kwargs):
        inquiry = self.get_object()
        payload = InquiryActionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            services.close_inquiry(
                inquiry,
                actor=request.user,
                note=payload.validated_data["note"],
            )
        except services.InvalidStatusTransition as exc:
            raise ValidationError({"status": str(exc)})
        return Response(
            InquirySerializer(
                inquiry, context=self.get_serializer_context()
            ).data
        )

    @action(detail=True, methods=["get"])
    def history(self, request, *args, **kwargs):
        inquiry = self.get_object()
        queryset = selectors.list_status_history(inquiry)
        page = self.paginate_queryset(queryset)
        serializer = InquiryStatusHistorySerializer(
            page if page is not None else queryset, many=True
        )
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)


class _TenantConfigurationPermissionMixin:
    """Reads for any tenant member; writes for Manager/Admin within the tenant."""

    def get_permissions(self):
        base = [IsAuthenticated(), IsTenantMember()]
        if self.request.method in SAFE_METHODS:
            return base
        return base + [IsTenantManagerOrAdmin()]


@extend_schema_view(
    list=extend_schema(summary="List inquiry categories", tags=["inquiries"]),
    create=extend_schema(summary="Create an inquiry category", tags=["inquiries"]),
    retrieve=extend_schema(summary="Retrieve an inquiry category", tags=["inquiries"]),
    update=extend_schema(summary="Update an inquiry category", tags=["inquiries"]),
    partial_update=extend_schema(
        summary="Partially update an inquiry category", tags=["inquiries"]
    ),
    destroy=extend_schema(summary="Delete an inquiry category", tags=["inquiries"]),
)
class InquiryCategoryViewSet(
    _TenantConfigurationPermissionMixin, TenantScopedModelViewSet
):
    """Tenant-scoped inquiry categories."""

    serializer_class = InquiryCategorySerializer
    search_fields = ("name", "code")
    filterset_fields = ("is_active",)
    ordering_fields = ("name", "code", "created_at")

    def get_queryset(self):
        return selectors.list_categories()


@extend_schema_view(
    list=extend_schema(summary="List inquiry priorities", tags=["inquiries"]),
    create=extend_schema(summary="Create an inquiry priority", tags=["inquiries"]),
    retrieve=extend_schema(summary="Retrieve an inquiry priority", tags=["inquiries"]),
    update=extend_schema(summary="Update an inquiry priority", tags=["inquiries"]),
    partial_update=extend_schema(
        summary="Partially update an inquiry priority", tags=["inquiries"]
    ),
    destroy=extend_schema(summary="Delete an inquiry priority", tags=["inquiries"]),
)
class InquiryPriorityViewSet(
    _TenantConfigurationPermissionMixin, TenantScopedModelViewSet
):
    """Tenant-scoped inquiry priority configuration."""

    serializer_class = InquiryPrioritySerializer
    search_fields = ("name", "code")
    filterset_fields = ("is_active", "is_default")
    ordering_fields = ("name", "code", "level", "created_at")

    def get_queryset(self):
        return selectors.list_priorities()
