"""App configuration for the shared ``common`` package."""

from django.apps import AppConfig


class CommonConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "common"
    verbose_name = "Common"

    def ready(self) -> None:
        # Backfill SQLite's JSON1 functions on builds that lack them so that
        # models.JSONField works on the local SQLite fallback (see
        # common/sqlite_json1.py). No-op on PostgreSQL.
        from common import sqlite_json1

        sqlite_json1.install()
