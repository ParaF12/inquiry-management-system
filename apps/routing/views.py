"""Routing API views (tenant-scoped).

Endpoints:

* ``/agent-profiles/`` ``/agent-skills/`` ``/agent-availability/`` — agent
  configuration for the tenant.
* ``POST /inquiries/{id}/assign/``            — assign (manual or strategy).
* ``POST /inquiries/{id}/reassign/``          — manually reassign an agent.
* ``GET  /inquiries/{id}/assignment-history/`` — the audit trail.

Authorization is deny-by-default and layered: every endpoint requires an active
tenant membership; agent configuration writes require Manager/Admin within the
tenant; assignment actions require Support Agent or above. The parent inquiry is
resolved through the visibility-aware inquiry selector, so a foreign tenant (or
a customer reaching someone else's ticket) gets a ``404``.
"""

from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response

from apps.inquiries import selectors as inquiry_selectors
from apps.tenants.mixins import TenantScopedModelViewSet, TenantScopedViewMixin
from apps.tenants.permissions import (
    IsTenantManagerOrAdmin,
    IsTenantMember,
    IsTenantSupportAgentOrAbove,
)

from . import selectors, services
from .models import (
    AgentAvailability,
    AgentProfile,
    AgentSkill,
    AssignmentHistory,
)
from .serializers import (
    AgentAvailabilitySerializer,
    AgentProfileSerializer,
    AgentProfileWriteSerializer,
    AgentSkillSerializer,
    AssignInquirySerializer,
    AssignmentHistorySerializer,
)


class Conflict(APIException):
    """HTTP 409 — used when an assignment already exists (duplicate guard)."""

    status_code = status.HTTP_409_CONFLICT
    default_code = "conflict"


# ---------------------------------------------------------------------------
# Agent configuration viewsets
# ---------------------------------------------------------------------------
class _TenantConfigurationPermissionMixin:
    """Reads for any tenant member; writes for Manager/Admin within the tenant."""

    def get_permissions(self):
        base = [IsAuthenticated(), IsTenantMember()]
        if self.request.method in SAFE_METHODS:
            return base
        return base + [IsTenantManagerOrAdmin()]


class _TenantAgentWritePermissionMixin:
    """Reads for any member; writes for Support Agent or above within the tenant."""

    def get_permissions(self):
        base = [IsAuthenticated(), IsTenantMember()]
        if self.request.method in SAFE_METHODS:
            return base
        return base + [IsTenantSupportAgentOrAbove()]


@extend_schema(tags=["routing"])
class AgentProfileViewSet(
    _TenantConfigurationPermissionMixin, TenantScopedModelViewSet
):
    """Tenant-scoped agent routing profiles."""

    queryset = AgentProfile.objects.none()
    serializer_class = AgentProfileSerializer
    search_fields = ("display_name", "user__email")
    filterset_fields = ("status", "department", "is_active", "accepts_auto_assignment")
    ordering_fields = ("created_at", "display_name", "status")

    def get_queryset(self):
        return selectors.list_agent_profiles().prefetch_related("skills")

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return AgentProfileWriteSerializer
        return AgentProfileSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        tenant = getattr(self.request, "tenant", None)
        if tenant is not None:
            context["workload_map"] = selectors.workload_map(tenant)
        return context

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = serializer.save()
        return Response(
            AgentProfileSerializer(
                profile, context=self.get_serializer_context()
            ).data,
            status=status.HTTP_201_CREATED,
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        profile = self.get_object()
        serializer = self.get_serializer(
            profile, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)
        profile = serializer.save()
        return Response(
            AgentProfileSerializer(
                profile, context=self.get_serializer_context()
            ).data
        )


@extend_schema(tags=["routing"])
class AgentSkillViewSet(
    _TenantConfigurationPermissionMixin, TenantScopedModelViewSet
):
    """Tenant-scoped agent skills."""

    queryset = AgentSkill.objects.none()
    serializer_class = AgentSkillSerializer
    search_fields = ("code", "name")
    filterset_fields = ("agent", "code")
    ordering_fields = ("code", "proficiency", "created_at")

    def get_queryset(self):
        return selectors.list_agent_skills()


@extend_schema(tags=["routing"])
class AgentAvailabilityViewSet(
    _TenantAgentWritePermissionMixin, TenantScopedModelViewSet
):
    """Tenant-scoped agent availability windows."""

    queryset = AgentAvailability.objects.none()
    serializer_class = AgentAvailabilitySerializer
    filterset_fields = ("agent", "weekday", "is_active")
    ordering_fields = ("weekday", "start_time")

    def get_queryset(self):
        return selectors.list_agent_availability()


# ---------------------------------------------------------------------------
# Inquiry assignment actions (nested under an inquiry)
# ---------------------------------------------------------------------------
class InquiryScopedViewMixin(TenantScopedViewMixin):
    """Resolve the bound tenant, then the (visible) parent inquiry."""

    permission_classes = [IsAuthenticated, IsTenantMember]

    def get_inquiry(self, inquiry_id):
        inquiry = inquiry_selectors.get_inquiry(
            inquiry_id, user=self.request.user
        )
        if inquiry is None:
            # 404 (never 403) so a foreign/owned-by-someone-else inquiry does
            # not leak its existence.
            raise NotFound("Inquiry not found.")
        return inquiry


@extend_schema(
    request=AssignInquirySerializer,
    responses={201: AssignmentHistorySerializer},
    tags=["routing"],
)
class InquiryAssignView(InquiryScopedViewMixin, generics.GenericAPIView):
    """Assign an inquiry to an agent (manual or automatic strategy)."""

    serializer_class = AssignInquirySerializer

    def get_permissions(self):
        return [
            IsAuthenticated(),
            IsTenantMember(),
            IsTenantSupportAgentOrAbove(),
        ]

    def post(self, request, inquiry_id, **kwargs):
        inquiry = self.get_inquiry(inquiry_id)
        payload = AssignInquirySerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            history = services.assign(
                inquiry,
                strategy=payload.validated_data["strategy"],
                agent=payload.validated_data.get("agent"),
                actor=request.user,
                note=payload.validated_data.get("note", ""),
            )
        except services.AlreadyAssigned as exc:
            raise Conflict(str(exc))
        except services.AssignmentError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(
            AssignmentHistorySerializer(history).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(
    request=AssignInquirySerializer,
    responses={201: AssignmentHistorySerializer},
    tags=["routing"],
)
class InquiryReassignView(InquiryScopedViewMixin, generics.GenericAPIView):
    """Manually reassign an already-assigned inquiry to a different agent."""

    serializer_class = AssignInquirySerializer

    def get_permissions(self):
        return [
            IsAuthenticated(),
            IsTenantMember(),
            IsTenantSupportAgentOrAbove(),
        ]

    def post(self, request, inquiry_id, **kwargs):
        inquiry = self.get_inquiry(inquiry_id)
        payload = AssignInquirySerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        if payload.validated_data.get("agent") is None:
            raise ValidationError({"agent": "An agent is required to reassign."})
        try:
            history = services.reassign_inquiry(
                inquiry,
                agent=payload.validated_data["agent"],
                actor=request.user,
                note=payload.validated_data.get("note", ""),
            )
        except services.AlreadyAssigned as exc:
            raise Conflict(str(exc))
        except services.AssignmentError as exc:
            raise ValidationError({"detail": str(exc)})
        return Response(
            AssignmentHistorySerializer(history).data,
            status=status.HTTP_201_CREATED,
        )


@extend_schema(
    responses=AssignmentHistorySerializer(many=True),
    tags=["routing"],
)
class InquiryAssignmentHistoryView(InquiryScopedViewMixin, generics.GenericAPIView):
    """The full assignment audit trail for an inquiry."""

    queryset = AssignmentHistory.objects.none()
    serializer_class = AssignmentHistorySerializer

    def get_permissions(self):
        return [IsAuthenticated(), IsTenantMember()]

    def get(self, request, inquiry_id, **kwargs):
        inquiry = self.get_inquiry(inquiry_id)
        queryset = selectors.list_assignment_history(inquiry)
        serializer = AssignmentHistorySerializer(queryset, many=True)
        return Response(serializer.data)
