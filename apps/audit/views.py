"""Read-only tenant audit feed.

There is no dedicated ``AuditLog`` model yet — this endpoint aggregates the
append-only trails that already exist (inquiry status history and assignment
history) into a single, tenant-scoped, newest-first feed for the management
dashboard. When a dedicated audit model lands in a later phase this view can
be swapped without changing the API shape.
"""

from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.inquiries.models import InquiryStatusHistory
from apps.routing.models import AssignmentHistory
from apps.tenants.mixins import TenantScopedViewMixin
from apps.tenants.permissions import IsTenantManagerOrAdmin, IsTenantMember
from rest_framework.permissions import IsAuthenticated


class AuditActorSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    full_name = serializers.CharField()


def _status_entries():
    qs = (
        InquiryStatusHistory.objects.alive()
        .select_related("changed_by", "inquiry")
        .order_by("-created_at")[:200]
    )
    for h in qs:
        yield {
            "id": f"status-{h.pk}",
            "occurred_at": h.created_at,
            "category": "status_change",
            "actor": _actor_payload(h.changed_by),
            "action": f"{h.from_status or 'new'} → {h.to_status}",
            "object_type": "inquiry",
            "object_id": str(h.inquiry_id),
            "summary": (
                f"Inquiry {h.inquiry.ticket_number} moved "
                f"{h.from_status or '∅'} → {h.to_status}"
                + (f" — {h.note}" if h.note else "")
            ),
        }


def _assignment_entries():
    qs = (
        AssignmentHistory.objects.alive()
        .select_related("agent", "previous_agent", "assigned_by", "inquiry")
        .order_by("-created_at")[:200]
    )
    for h in qs:
        yield {
            "id": f"assign-{h.pk}",
            "occurred_at": h.created_at,
            "category": "assignment",
            "actor": _actor_payload(h.assigned_by),
            "action": f"{h.strategy} assignment",
            "object_type": "inquiry",
            "object_id": str(h.inquiry_id),
            "summary": (
                f"Inquiry {h.inquiry.ticket_number} assigned via {h.strategy}"
                + (f" — {h.note}" if h.note else "")
            ),
        }


def _actor_payload(user):
    if user is None:
        return None
    return {"id": user.pk, "email": user.email, "full_name": user.full_name}


class AuditLogListView(TenantScopedViewMixin, APIView):
    """Merged, newest-first audit feed for the resolved tenant."""

    permission_classes = [IsAuthenticated, IsTenantMember, IsTenantManagerOrAdmin]

    def get(self, request, *args, **kwargs):
        entries = sorted(
            [*_status_entries(), *_assignment_entries()],
            key=lambda e: e["occurred_at"],
            reverse=True,
        )
        return Response({"count": len(entries), "results": entries})
