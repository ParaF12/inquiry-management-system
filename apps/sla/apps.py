"""App configuration for the sla context."""

from django.apps import AppConfig


class SlaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.sla"
    label = "sla"
    verbose_name = "SLA"

    def ready(self) -> None:
        # Import the receivers so the inbound wiring (inquiry created / agent
        # replied / status changed) is connected once the app registry is ready.
        from . import signals  # noqa: F401

