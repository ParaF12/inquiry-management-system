"""Account (identity) API views.

Views stay thin: they authorize, validate via serializers, delegate to services,
and shape the response. No business logic lives here.
"""

from django.contrib.auth import get_user_model
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.views import TokenRefreshView as SimpleTokenRefreshView

from apps.rbac.models import RoleCode
from apps.tenants.mixins import TenantScopedViewMixin
from apps.tenants.models import MembershipStatus
from apps.tenants.permissions import HasTenantRole, IsTenantMember
from .serializers import (
    AdminUserSerializer,
    ChangePasswordSerializer,
    LoginSerializer,
    LogoutSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegisterSerializer,
    UserRolesUpdateSerializer,
    UserSerializer,
)
from .services import (
    register_user,
    request_password_reset,
    set_password,
    set_user_active,
    set_user_tenant_roles,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------
class RegisterView(generics.GenericAPIView):
    """Self-service account registration."""

    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"

    @extend_schema(
        responses={201: UserSerializer},
        summary="Register a new account",
        tags=["auth"],
    )
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = register_user(**serializer.validated_data)
        return Response(
            UserSerializer(user).data, status=status.HTTP_201_CREATED
        )


# ---------------------------------------------------------------------------
# Authentication (JWT)
# ---------------------------------------------------------------------------
@extend_schema_view(
    post=extend_schema(
        summary="Obtain JWT access & refresh tokens", tags=["auth"]
    )
)
class LoginView(TokenObtainPairView):
    """Email + password login. Returns access/refresh tokens and the profile."""

    serializer_class = LoginSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


@extend_schema_view(
    post=extend_schema(
        summary="Rotate access token (and refresh token)", tags=["auth"]
    )
)
class TokenRefreshView(SimpleTokenRefreshView):
    """Exchange a refresh token for a new access (and rotated refresh) token."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_refresh"


class LogoutView(APIView):
    """Blacklist a refresh token so it can no longer be used."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        request=LogoutSerializer,
        responses={205: None},
        summary="Log out (blacklist refresh token)",
        tags=["auth"],
    )
    def post(self, request, *args, **kwargs):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            RefreshToken(serializer.validated_data["refresh"]).blacklist()
        except TokenError:
            raise ValidationError(
                {"refresh": "Token is invalid or already expired."}
            )
        return Response(status=status.HTTP_205_RESET_CONTENT)


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
@extend_schema_view(
    get=extend_schema(
        responses=UserSerializer,
        summary="Retrieve the current authenticated user",
        tags=["auth"],
    ),
    patch=extend_schema(
        request=UserSerializer,
        responses=UserSerializer,
        summary="Update the current user's profile",
        tags=["auth"],
    ),
)
class MeView(generics.RetrieveUpdateAPIView):
    """Read or update the authenticated user's own profile."""

    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user


class ChangePasswordView(APIView):
    """Change the authenticated user's own password."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=ChangePasswordSerializer,
        responses={204: None},
        summary="Change own password",
        tags=["auth"],
    )
    def post(self, request, *args, **kwargs):
        serializer = ChangePasswordSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        set_password(request.user, serializer.validated_data["new_password"])
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------
class PasswordResetRequestView(APIView):
    """Request a password-reset email (response never reveals account existence)."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(
        request=PasswordResetRequestSerializer,
        responses={202: None},
        summary="Request a password reset email",
        tags=["auth"],
    )
    def post(self, request, *args, **kwargs):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request_password_reset(serializer.validated_data["email"])
        return Response(
            {"detail": "If the email exists, a reset link has been sent."},
            status=status.HTTP_202_ACCEPTED,
        )


class PasswordResetConfirmView(APIView):
    """Complete a password reset using the emailed uid + token."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_reset"

    @extend_schema(
        request=PasswordResetConfirmSerializer,
        responses={200: None},
        summary="Confirm a password reset",
        tags=["auth"],
    )
    def post(self, request, *args, **kwargs):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        set_password(
            serializer.validated_data["user"],
            serializer.validated_data["new_password"],
        )
        return Response({"detail": "Password has been reset."})


# ---------------------------------------------------------------------------
# User management (administrative)
# ---------------------------------------------------------------------------
@extend_schema_view(
    list=extend_schema(summary="List users", tags=["users"]),
    retrieve=extend_schema(summary="Retrieve a user", tags=["users"]),
    activate=extend_schema(summary="Activate a user", tags=["users"]),
    deactivate=extend_schema(summary="Deactivate a user", tags=["users"]),
    set_roles=extend_schema(
        request=UserRolesUpdateSerializer,
        responses=AdminUserSerializer,
        summary="Replace a user's roles",
        tags=["users"],
    ),
)
class UserViewSet(TenantScopedViewMixin, viewsets.ReadOnlyModelViewSet):
    """Tenant-scoped user directory: activation, deactivation and role mapping.

    Restricted to Managers and System Administrators *within the resolved
    tenant*. The queryset only ever contains users holding an active
    membership in ``request.tenant`` — a manager of one tenant can neither
    see nor modify users of another, and object lookups outside the tenant
    return 404.
    """

    serializer_class = AdminUserSerializer
    permission_classes = [
        IsAuthenticated,
        IsTenantMember,
        HasTenantRole(RoleCode.MANAGER, RoleCode.SYSTEM_ADMIN),
    ]
    http_method_names = ["get", "post", "head", "options"]
    search_fields = ("email", "full_name")
    filterset_fields = ("is_active", "is_staff")
    ordering_fields = ("email", "date_joined", "last_login")

    def get_queryset(self):
        tenant = self.request.tenant
        return (
            User.objects.filter(
                memberships__tenant=tenant,
                memberships__status=MembershipStatus.ACTIVE,
                memberships__deleted_at__isnull=True,
            )
            .distinct()
            .prefetch_related("roles")
            .order_by("email")
        )

    @action(detail=True, methods=["post"])
    def activate(self, request, *args, **kwargs):
        user = self.get_object()
        set_user_active(user, is_active=True)
        return Response(AdminUserSerializer(user).data)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, *args, **kwargs):
        user = self.get_object()
        if user == request.user:
            raise ValidationError(
                {"detail": "You cannot deactivate your own account."}
            )
        set_user_active(user, is_active=False)
        return Response(AdminUserSerializer(user).data)

    @action(detail=True, methods=["post"], url_path="roles")
    def set_roles(self, request, *args, **kwargs):
        user = self.get_object()
        serializer = UserRolesUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        set_user_tenant_roles(
            user, self.request.tenant, serializer.validated_data["roles"]
        )
        user.refresh_from_db()
        return Response(AdminUserSerializer(user).data)
