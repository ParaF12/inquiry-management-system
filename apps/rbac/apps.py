"""App configuration for the rbac context."""

from django.apps import AppConfig


class RbacConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.rbac"
    label = "rbac"
    verbose_name = "Access Control"
