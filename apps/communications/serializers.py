"""Serializers for the communications context.

Read representations nest a compact sender and the message's attachments; the
write serializers validate the message envelope (never trusting a client-set
message type) and the upload policy (size, extension, content type).
"""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from . import selectors, services
from .models import (
    InquiryAttachment,
    InquiryMessage,
    MessageType,
    validate_attachment_file,
)

User = get_user_model()


class MessageSenderSerializer(serializers.ModelSerializer):
    """Compact sender representation."""

    class Meta:
        model = User
        fields = ("id", "email", "full_name")
        read_only_fields = fields


class InquiryAttachmentSerializer(serializers.ModelSerializer):
    """Read representation of an attachment.

    The raw storage path/URL is deliberately **not** exposed — clients receive a
    ``download_url`` pointing at the authorized download endpoint instead, so
    file access is always re-checked.
    """

    download_url = serializers.SerializerMethodField()

    class Meta:
        model = InquiryAttachment
        fields = (
            "id",
            "original_filename",
            "content_type",
            "file_size",
            "download_url",
            "created_at",
        )
        read_only_fields = fields

    def get_download_url(self, obj: InquiryAttachment) -> str:
        request = self.context.get("request")
        inquiry = self.context.get("inquiry")
        inquiry_id = (
            inquiry.id if inquiry is not None else obj.message.inquiry_id
        )
        version = getattr(request, "version", None) or "v1"
        path = (
            f"/api/{version}/inquiries/{inquiry_id}"
            f"/attachments/{obj.id}/download/"
        )
        if request is None:
            return path
        return request.build_absolute_uri(path)


class InquiryMessageSerializer(serializers.ModelSerializer):
    """Read representation of a conversation message."""

    sender = MessageSenderSerializer(read_only=True)
    attachments = InquiryAttachmentSerializer(many=True, read_only=True)
    read_count = serializers.SerializerMethodField()
    is_read = serializers.SerializerMethodField()

    class Meta:
        model = InquiryMessage
        fields = (
            "id",
            "message_type",
            "content",
            "is_internal",
            "sender",
            "attachments",
            "is_read",
            "read_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_read_count(self, obj: InquiryMessage) -> int:
        annotated = getattr(obj, "read_count", None)
        if annotated is not None:
            return annotated
        return obj.read_statuses.filter(
            is_read=True, deleted_at__isnull=True
        ).count()

    def get_is_read(self, obj: InquiryMessage) -> bool:
        status_map = self.context.get("read_status_map")
        if status_map is not None:
            return bool(status_map.get(obj.pk, False))
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return False
        return obj.read_statuses.filter(
            user=user, is_read=True, deleted_at__isnull=True
        ).exists()


class InquiryMessageCreateSerializer(serializers.Serializer):
    """Write serializer for posting a message.

    ``message_type``/``is_internal`` are advisory: the service derives the final
    type from the caller's role, so a customer cannot smuggle in an internal
    note or an agent reply. They are validated here to fail fast with a ``400``.
    """

    content = serializers.CharField(allow_blank=False, trim_whitespace=True)
    message_type = serializers.ChoiceField(
        choices=MessageType.choices, required=False
    )
    is_internal = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        user = self.context["request"].user
        wants_internal = bool(
            attrs.get("is_internal")
            or attrs.get("message_type") == MessageType.INTERNAL
        )
        if wants_internal and not selectors.can_view_internal(user):
            raise serializers.ValidationError(
                {"is_internal": "Only staff may post internal notes."}
            )
        if (
            attrs.get("message_type") == MessageType.AGENT_REPLY
            and not selectors.can_view_internal(user)
        ):
            raise serializers.ValidationError(
                {"message_type": "Only staff may post agent replies."}
            )
        return attrs

    def create(self, validated_data):
        inquiry = self.context["inquiry"]
        request = self.context["request"]
        return services.post_message(
            inquiry=inquiry,
            sender=request.user,
            content=validated_data["content"],
            message_type=validated_data.get("message_type"),
            is_internal=validated_data.get("is_internal", False),
            actor=request.user,
        )


class InquiryAttachmentCreateSerializer(serializers.Serializer):
    """Write serializer for uploading an attachment onto a message."""

    message = serializers.PrimaryKeyRelatedField(
        queryset=InquiryMessage.all_objects.alive()
    )
    file = serializers.FileField()

    def validate_message(self, value: InquiryMessage) -> InquiryMessage:
        inquiry = self.context["inquiry"]
        user = self.context["request"].user
        # Re-resolve through the visibility-aware selector: a foreign or
        # customer-hidden (internal) message must not be referenceable.
        message = selectors.get_message(inquiry, value.pk, user=user)
        if message is None:
            raise serializers.ValidationError(
                "Message does not belong to this inquiry."
            )
        return message

    def validate_file(self, value):
        try:
            validate_attachment_file(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages)
        return value

    def create(self, validated_data):
        return services.create_attachment(
            message=validated_data["message"],
            uploaded_file=validated_data["file"],
            uploader=self.context["request"].user,
        )
