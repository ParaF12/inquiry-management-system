"""Config package.

Exposes the Celery application so shared tasks are always importable.
"""

from .celery import app as celery_app

__all__ = ("celery_app",)
