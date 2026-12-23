"""Development settings.

Optimised for local work: verbose errors, permissive hosts, console email.
"""

from .base import *  # noqa: F401,F403
from .base import BASE_DIR, INSTALLED_APPS, MIDDLEWARE  # noqa: F401

DEBUG = True

ALLOWED_HOSTS = ["*"]

# Local development has no Redis/RabbitMQ by default, so keep the in-memory
# cache and console email backends from base.py.

# Show emails in the console during development.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# Useful for django-debug-toolbar-style tooling if added later.
INTERNAL_IPS = ["127.0.0.1"]

# Static files are served by Django's staticfiles app while DEBUG=True.
