"""SLA API views (tenant-scoped).

Endpoints (mounted under ``/api/<version>/sla/``):

* ``/business-hours/`` ``/holiday-calendars/`` ``/sla-policies/``
  ``/escalation-rules/`` — tenant SLA configuration.
* ``/instances/`` — the live SLA clocks (read-only) plus manual ``pause`` /
  ``resume`` / ``evaluate`` actions.
* ``/report/`` — an aggregate SLA performance summary for the tenant.

Authorization is deny-by-default and layered: every endpoint requires an active
tenant membership; configuration writes require Manager/Admin within the tenant;
instance actions and the report require Support Agent or above. Instance
visibility reuses the inquiry selector, so a customer only ever sees the clocks
of their own inquiries.
"""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.decorators import action
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response

from apps.tenants.mixins import TenantScopedModelViewSet, TenantScopedViewMixin
from apps.tenants.permissions import (
    IsTenantManagerOrAdmin,
    IsTenantMember,
    IsTenantSupportAgentOrAbove,
)

from . import selectors, services
from .models import (
    BusinessHours,
    EscalationRule,
    SLAInstance,
    SLAPolicy,
    HolidayCalendar,
)
from .serializers import (
    BusinessHoursSerializer,
    EscalationRuleSerializer,
    EscalationRuleWriteSerializer,
    HolidayCalendarSerializer,
    SLAActionSerializer,
    SLAInstanceSerializer,
    SLAPolicySerializer,
    SLAPolicyWriteSerializer,
    SLAReportSerializer,
)


class _TenantConfigurationPermissionMixin:
    """Reads for any tenant member; writes for Manager/Admin within the tenant."""

    def get_permissions(self):
        base = [IsAuthenticated(), IsTenantMember()]
        if self.request.method in SAFE_METHODS:
            return base
        return base + [IsTenantManagerOrAdmin()]


# ---------------------------------------------------------------------------
# Configuration viewsets
# ---------------------------------------------------------------------------
@extend_schema(tags=["sla"])
class BusinessHoursViewSet(
    _TenantConfigurationPermissionMixin, TenantScopedModelViewSet
):
    """Tenant-scoped weekly working calendars."""

    queryset = BusinessHours.objects.none()
    serializer_class = BusinessHoursSerializer
    search_fields = ("name", "timezone")
    filterset_fields = ("is_default", "is_active")
    ordering_fields = ("name", "created_at")

    def get_queryset(self):
        return selectors.list_business_hours()


@extend_schema(tags=["sla"])
class HolidayCalendarViewSet(
    _TenantConfigurationPermissionMixin, TenantScopedModelViewSet
):
    """Tenant-scoped holiday calendars."""

    queryset = HolidayCalendar.objects.none()
    serializer_class = HolidayCalendarSerializer
    search_fields = ("name",)
    filterset_fields = ("is_default", "is_active")
    ordering_fields = ("name", "created_at")

    def get_queryset(self):
        return selectors.list_holiday_calendars()


@extend_schema(tags=["sla"])
class SLAPolicyViewSet(_TenantConfigurationPermissionMixin, TenantScopedModelViewSet):
    """Tenant-scoped SLA policies."""

    queryset = SLAPolicy.objects.none()
    serializer_class = SLAPolicySerializer
    search_fields = ("name",)
    filterset_fields = ("priority", "is_default", "is_active")
    ordering_fields = ("name", "created_at")

    def get_queryset(self):
        return selectors.list_policies()

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return SLAPolicyWriteSerializer
        return SLAPolicySerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        policy = serializer.save()
        return Response(
            SLAPolicySerializer(policy, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        policy = self.get_object()
        serializer = self.get_serializer(policy, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        policy = serializer.save()
        return Response(
            SLAPolicySerializer(policy, context=self.get_serializer_context()).data
        )


@extend_schema(tags=["sla"])
class EscalationRuleViewSet(
    _TenantConfigurationPermissionMixin, TenantScopedModelViewSet
):
    """Tenant-scoped escalation rules."""

    queryset = EscalationRule.objects.none()
    serializer_class = EscalationRuleSerializer
    search_fields = ("name",)
    filterset_fields = ("policy", "trigger", "action", "is_active")
    ordering_fields = ("order", "created_at")

    def get_queryset(self):
        return selectors.list_escalation_rules()

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return EscalationRuleWriteSerializer
        return EscalationRuleSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rule = serializer.save()
        return Response(
            EscalationRuleSerializer(rule, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        rule = self.get_object()
        serializer = self.get_serializer(rule, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        rule = serializer.save()
        return Response(
            EscalationRuleSerializer(rule, context=self.get_serializer_context()).data
        )


# ---------------------------------------------------------------------------
# SLA instances (read-only + actions)
# ---------------------------------------------------------------------------
@extend_schema_view(
    list=extend_schema(summary="List SLA instances", tags=["sla"]),
    retrieve=extend_schema(summary="Retrieve an SLA instance", tags=["sla"]),
    pause=extend_schema(
        request=SLAActionSerializer,
        responses=SLAInstanceSerializer,
        summary="Pause an SLA clock",
        tags=["sla"],
    ),
    resume=extend_schema(
        request=SLAActionSerializer,
        responses=SLAInstanceSerializer,
        summary="Resume an SLA clock",
        tags=["sla"],
    ),
    evaluate=extend_schema(
        request=None,
        responses=SLAInstanceSerializer,
        summary="Evaluate an SLA clock now",
        tags=["sla"],
    ),
)
class SLAInstanceViewSet(TenantScopedModelViewSet):
    """The live SLA clocks for the tenant (read-only + manual actions)."""

    queryset = SLAInstance.objects.none()
    serializer_class = SLAInstanceSerializer
    http_method_names = ["get", "head", "options", "post"]
    filterset_fields = ("status", "inquiry", "policy")
    ordering_fields = ("created_at", "first_response_due_at", "resolution_due_at")

    def get_queryset(self):
        return selectors.list_instances(user=self.request.user)

    def get_permissions(self):
        base = [IsAuthenticated(), IsTenantMember()]
        if self.action in ("pause", "resume", "evaluate"):
            return base + [IsTenantSupportAgentOrAbove()]
        return base

    @action(detail=True, methods=["post"])
    def pause(self, request, *args, **kwargs):
        instance = services.pause_sla(self.get_object())
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=["post"])
    def resume(self, request, *args, **kwargs):
        instance = services.resume_sla(self.get_object())
        return Response(self.get_serializer(instance).data)

    @action(detail=True, methods=["post"])
    def evaluate(self, request, *args, **kwargs):
        instance = self.get_object()
        services.evaluate_instance(instance)
        instance.refresh_from_db()
        return Response(self.get_serializer(instance).data)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
@extend_schema(
    responses=SLAReportSerializer,
    tags=["sla"],
)
class SLAReportView(TenantScopedViewMixin, generics.GenericAPIView):
    """Aggregate SLA performance for the tenant."""

    serializer_class = SLAReportSerializer

    def get_permissions(self):
        return [
            IsAuthenticated(),
            IsTenantMember(),
            IsTenantSupportAgentOrAbove(),
        ]

    def get(self, request, *args, **kwargs):
        report = selectors.sla_report(tenant=request.tenant)
        return Response(SLAReportSerializer(report).data)
