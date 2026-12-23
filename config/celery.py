"""Celery application factory.

The Celery app is exposed as ``config.celery.app`` and re-exported from
``config/__init__.py`` so that ``@shared_task`` decorators are bound to it.
"""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")

app = Celery("ims")

# Read configuration from Django settings using the CELERY_ namespace.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Discover tasks.py modules across installed apps.
app.autodiscover_tasks()


@app.task(bind=True, ignore_result=True)
def debug_task(self) -> None:  # pragma: no cover - diagnostic helper
    """Simple diagnostic task used to verify worker connectivity."""
    print(f"Request: {self.request!r}")
