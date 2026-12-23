"""Tenant-specific configuration.

Each tenant stores a ``settings`` JSON document. To keep behaviour predictable,
this module defines the platform defaults, deep-merges them with what the tenant
has configured, and exposes typed accessors. New keys can be added without a
schema migration; unknown keys are preserved for forward compatibility.
"""

import copy
from typing import Any, Dict, Optional

# Platform defaults applied to every tenant unless overridden.
DEFAULT_TENANT_SETTINGS: Dict[str, Any] = {
    "locale": "en",
    "timezone": "UTC",
    "date_format": "YYYY-MM-DD",
    "currency": "USD",
    "branding": {
        "primary_color": "#000000",
        "logo_url": "",
        "display_name": "",
    },
    "features": {
        "portal_enabled": True,
        "attachments_enabled": True,
        "sso_enabled": False,
    },
    "sla": {
        "default_first_response_minutes": 60,
        "default_resolution_minutes": 480,
    },
    "notifications": {
        "email_enabled": True,
        "in_app_enabled": True,
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base``."""
    merged = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if (
            key in merged
            and isinstance(merged[key], dict)
            and isinstance(value, dict)
        ):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def resolve_tenant_settings(tenant) -> Dict[str, Any]:
    """Return the effective settings for ``tenant`` (defaults + overrides)."""
    stored = getattr(tenant, "settings", None) or {}
    return _deep_merge(DEFAULT_TENANT_SETTINGS, stored)


def get_tenant_setting(tenant, key: str, default: Optional[Any] = None) -> Any:
    """Read a single (possibly dotted) setting, e.g. ``branding.primary_color``."""
    value: Any = resolve_tenant_settings(tenant)
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return default
        value = value[part]
    return value


def merge_tenant_settings(tenant, updates: Dict[str, Any]) -> Dict[str, Any]:
    """Merge ``updates`` into the tenant's stored settings and return the result.

    The caller is responsible for persisting the returned document.
    """
    current = getattr(tenant, "settings", None) or {}
    return _deep_merge(current, updates or {})
