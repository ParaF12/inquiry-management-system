"""Custom user model.

Email is the unique identifier. Tenant membership and role assignment are
modelled separately (see docs/database-erd.md — MEMBERSHIP) and added in
Phase 2's access-control work; this model stays minimal and auth-focused.
"""

import uuid

from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin,
)
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    """Manager for the email-based custom user model."""

    use_in_migrations = True

    def _create_user(self, email: str, password: str, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str = None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str = None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Platform user, unique by email across all tenants."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True, db_index=True)
    full_name = models.CharField(max_length=255, blank=True)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    is_mfa_enabled = models.BooleanField(default=False)

    roles = models.ManyToManyField(
        "rbac.Role",
        related_name="users",
        blank=True,
        help_text="RBAC roles granted to the user (platform-scoped for now).",
    )

    date_joined = models.DateTimeField(default=timezone.now)
    last_login = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list = []

    class Meta:
        verbose_name = "User"
        verbose_name_plural = "Users"
        ordering = ("-date_joined",)

    def __str__(self) -> str:
        return self.email

    @property
    def display_name(self) -> str:
        return self.full_name or self.email

    @property
    def role_codes(self) -> set:
        """Set of role codes granted to this user."""
        return set(self.roles.values_list("code", flat=True))

    def has_role(self, *codes: str) -> bool:
        """True if the user holds any of the given role codes.

        Superusers implicitly satisfy every role check.
        """
        if self.is_superuser:
            return True
        return bool(self.role_codes.intersection(codes))

    def has_permission_code(self, code: str) -> bool:
        """True if any held role grants the ``app_label.codename`` permission."""
        if self.is_superuser:
            return True
        return self.roles.filter(
            permissions__codename=code.split(".")[-1],
            permissions__content_type__app_label=code.split(".")[0],
        ).exists()
