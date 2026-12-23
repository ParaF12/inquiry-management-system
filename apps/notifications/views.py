"""API for in-app notifications and the delivery ledger (history).

* ``GET  /notifications/``               — the caller's in-app inbox
* ``GET  /notifications/unread-count/``  — badge count
* ``POST /notifications/{id}/read/``     — mark one read
* ``POST /notifications/read-all/``      — mark all read
* ``GET  /notification-deliveries/``     — the caller's delivery history
"""

from rest_framework import serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.mixins import TenantScopedViewMixin

from .models import Notification, NotificationDelivery
from .services import mark_read


class NotificationSerializer(serializers.ModelSerializer):
    inquiry_ticket = serializers.SerializerMethodField()

    class Meta:
        model = Notification
        fields = (
            "id",
            "event_type",
            "level",
            "title",
            "body",
            "inquiry",
            "inquiry_ticket",
            "data",
            "is_read",
            "read_at",
            "created_at",
        )
        read_only_fields = fields

    def get_inquiry_ticket(self, obj):
        ticket = (obj.data or {}).get("ticket_number")
        return ticket or ""


class DeliverySerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationDelivery
        fields = (
            "id",
            "event_type",
            "channel",
            "status",
            "attempts",
            "sent_at",
            "error",
            "created_at",
        )
        read_only_fields = fields


class _InboxBase(TenantScopedViewMixin, APIView):
    permission_classes = [IsAuthenticated]


class NotificationListView(_InboxBase):
    """The caller's in-app notifications, newest first."""

    def get(self, request, *args, **kwargs):
        qs = (
            Notification.objects.alive()
            .filter(recipient=request.user)
            .order_by("-created_at")
        )
        unread_only = request.query_params.get("unread") == "true"
        if unread_only:
            qs = qs.filter(is_read=False)
        paginator = PageNumberPagination()
        paginator.page_size = 25
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(
            NotificationSerializer(page, many=True).data
        )


class NotificationUnreadCountView(_InboxBase):
    def get(self, request, *args, **kwargs):
        count = (
            Notification.objects.alive()
            .filter(recipient=request.user, is_read=False)
            .count()
        )
        return Response({"unread": count})


class NotificationReadView(_InboxBase):
    def post(self, request, pk, *args, **kwargs):
        notification = Notification.objects.alive().filter(pk=pk).first()
        if notification is None:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        try:
            mark_read(notification, request.user)
        except PermissionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response(NotificationSerializer(notification).data)


class NotificationReadAllView(_InboxBase):
    def post(self, request, *args, **kwargs):
        from django.utils import timezone

        updated = (
            Notification.objects.alive()
            .filter(recipient=request.user, is_read=False)
            .update(is_read=True, read_at=timezone.now())
        )
        return Response({"marked": updated})


class NotificationDeliveryListView(_InboxBase):
    """The caller's own delivery history (notification history per user)."""

    def get(self, request, *args, **kwargs):
        qs = (
            NotificationDelivery.objects.alive()
            .filter(recipient=request.user)
            .order_by("-created_at")
        )
        channel = request.query_params.get("channel")
        if channel:
            qs = qs.filter(channel=channel)
        paginator = PageNumberPagination()
        paginator.page_size = 25
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(DeliverySerializer(page, many=True).data)
