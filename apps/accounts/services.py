"""Use-case services for the accounts (identity) context.

Business rules live here — registration, activation, password lifecycle and
token revocation — never in views. Cross-module access goes through the rbac
selectors rather than importing another app's models directly.
"""

from typing import Iterable, Optional

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import transaction
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.rbac.models import RoleCode
from apps.rbac.selectors import get_role_by_code, roles_for_codes
from apps.tenants.selectors import get_active_membership
from apps.tenants.services import set_membership_roles
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Registration & roles
# ---------------------------------------------------------------------------
@transaction.atomic
def register_user(*, email: str, password: str, full_name: str = ""):
    """Create a new user and grant the default (Customer) role."""
    user = User.objects.create_user(
        email=email, password=password, full_name=full_name
    )
    default_role = get_role_by_code(RoleCode.CUSTOMER)
    if default_role is not None:
        user.roles.add(default_role)
    return user


@transaction.atomic
def set_user_roles_by_codes(user, codes: Iterable[str]):
    """Replace a user's *platform* roles with those identified by ``codes``.

    Changing roles revokes outstanding tokens so new grants take effect
    immediately and stale privileges cannot be exercised.
    """
    user.roles.set(roles_for_codes(codes))
    revoke_user_tokens(user)
    return user


@transaction.atomic
def set_user_tenant_roles(user, tenant, codes: Iterable[str]):
    """Replace a user's roles *within one tenant*.

    Tenant authorization is the union of platform roles and the per-tenant
    membership roles (``effective_tenant_role_codes``). Writing only the
    platform side would leave stale membership grants in place — and writing
    only membership roles would leave stale platform grants — so this updates
    both sides coherently:

    * the membership's roles become exactly ``codes``;
    * the platform role set is reduced to ``SYSTEM_ADMIN`` (a genuinely
      platform-wide grant) so tenant-level changes can never leak privileges
      into *other* tenants the user belongs to.

    Outstanding tokens are revoked so the change takes effect immediately.
    """
    membership = get_active_membership(user, tenant)
    if membership is not None:
        set_membership_roles(membership, list(codes))
    platform_roles = [
        role
        for role in roles_for_codes(codes)
        if role.code == RoleCode.SYSTEM_ADMIN
    ]
    user.roles.set(platform_roles)
    revoke_user_tokens(user)
    return user


# ---------------------------------------------------------------------------
# Activation
# ---------------------------------------------------------------------------
@transaction.atomic
def set_user_active(user, *, is_active: bool):
    """Activate or deactivate a user; deactivation revokes their tokens."""
    user.is_active = is_active
    user.save(update_fields=["is_active", "updated_at"])
    if not is_active:
        revoke_user_tokens(user)
    return user


# ---------------------------------------------------------------------------
# Password lifecycle
# ---------------------------------------------------------------------------
def request_password_reset(email: str) -> Optional[str]:
    """Email a reset link if an active account exists; never reveals existence.

    Returns the generated link (used for logging/tests); the API response is
    always the same regardless of whether the account exists.
    """
    user = User.objects.filter(email__iexact=email, is_active=True).first()
    if user is None:
        return None

    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    reset_link = f"{settings.FRONTEND_RESET_URL}?uid={uid}&token={token}"

    send_mail(
        subject="Reset your Inquiry Management System password",
        message=(
            "We received a request to reset your password.\n\n"
            f"Reset it here: {reset_link}\n\n"
            "If you did not request this, you can safely ignore this email."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=True,
    )
    return reset_link


@transaction.atomic
def set_password(user, new_password: str):
    """Set a new password and invalidate all existing tokens/sessions."""
    user.set_password(new_password)
    user.save(update_fields=["password", "updated_at"])
    revoke_user_tokens(user)
    return user


# ---------------------------------------------------------------------------
# Token revocation
# ---------------------------------------------------------------------------
def revoke_user_tokens(user) -> int:
    """Blacklist every outstanding refresh token belonging to ``user``.

    Used on password change/reset, deactivation and role changes so that
    existing tokens cannot be replayed (mirrors docs/security-design.md §4).
    """
    count = 0
    for token in OutstandingToken.objects.filter(user=user):
        _, created = BlacklistedToken.objects.get_or_create(token=token)
        count += int(created)
    return count
