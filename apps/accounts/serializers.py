"""Serializers for the accounts (identity) context.

All responses expose only non-sensitive fields; password hashes and raw tokens
are never serialized.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from apps.rbac.models import Role
from apps.rbac.serializers import RoleSerializer

User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    """Profile representation of a user. ``full_name`` is the only writable field."""

    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "full_name",
            "is_mfa_enabled",
            "is_active",
            "date_joined",
            "roles",
        )
        read_only_fields = (
            "id",
            "email",
            "is_mfa_enabled",
            "is_active",
            "date_joined",
            "roles",
        )

    def get_roles(self, obj: User) -> list:
        return sorted(obj.role_codes)


class AdminUserSerializer(serializers.ModelSerializer):
    """Read-only administrative view of a user, including role objects."""

    roles = RoleSerializer(many=True, read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "full_name",
            "is_active",
            "is_staff",
            "is_mfa_enabled",
            "roles",
            "date_joined",
            "last_login",
        )
        read_only_fields = fields


class RegisterSerializer(serializers.Serializer):
    """Validate a self-service registration request."""

    email = serializers.EmailField()
    full_name = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )
    password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )
    password_confirm = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate_email(self, value: str) -> str:
        value = User.objects.normalize_email(value)
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "A user with this email already exists."
            )
        return value

    def validate(self, attrs: dict) -> dict:
        if attrs.get("password") != attrs.get("password_confirm"):
            raise serializers.ValidationError(
                {"password_confirm": "Passwords do not match."}
            )
        validate_password(attrs["password"])
        attrs.pop("password_confirm", None)
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    """Validate a self-service password change."""

    old_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )
    new_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )
    new_password_confirm = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate_old_password(self, value: str) -> str:
        user = self.context["request"].user
        if not user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate(self, attrs: dict) -> dict:
        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError(
                {"new_password_confirm": "Passwords do not match."}
            )
        validate_password(attrs["new_password"], self.context["request"].user)
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    """Validate a uid + token password reset and resolve the target user."""

    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )
    new_password_confirm = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate(self, attrs: dict) -> dict:
        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError(
                {"new_password_confirm": "Passwords do not match."}
            )

        try:
            user_id = force_str(urlsafe_base64_decode(attrs["uid"]))
            user = User.objects.get(pk=user_id)
        except (User.DoesNotExist, ValueError, TypeError, OverflowError):
            raise serializers.ValidationError(
                {"uid": "This password reset link is invalid."}
            )

        if not default_token_generator.check_token(user, attrs["token"]):
            raise serializers.ValidationError(
                {"token": "This password reset link is invalid or has expired."}
            )

        validate_password(attrs["new_password"], user)
        attrs["user"] = user
        return attrs


class UserRolesUpdateSerializer(serializers.Serializer):
    """Assign roles to a user by role code (validated by the service)."""

    roles = serializers.ListField(
        child=serializers.SlugField(max_length=64),
        allow_empty=True,
    )

    def validate_roles(self, value: list) -> list:
        known = set(Role.objects.values_list("code", flat=True))
        unknown = [code for code in value if code not in known]
        if unknown:
            raise serializers.ValidationError(
                f"Unknown role code(s): {', '.join(sorted(unknown))}."
            )
        return value


class LogoutSerializer(serializers.Serializer):
    """A refresh token to blacklist on logout."""

    refresh = serializers.CharField()


class LoginSerializer(TokenObtainPairSerializer):
    """Email/password login returning access+refresh plus the user profile.

    Inactive accounts are rejected by the underlying authentication backend
    (``ModelBackend`` refuses inactive users), yielding a 401.
    """

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        # Non-sensitive claims only; never embed credentials.
        token["email"] = user.email
        token["roles"] = sorted(user.role_codes)
        return token

    def validate(self, attrs: dict) -> dict:
        data = super().validate(attrs)
        data["user"] = UserSerializer(self.user).data
        return data
