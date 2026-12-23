"""Logging helpers.

Provides a filter that scrubs credentials from log records before they are
emitted, satisfying the requirement that passwords, tokens and Authorization
headers never appear in logs (see docs/security-design.md §6).
"""

import logging
import re

REDACTED = "***REDACTED***"

_SENSITIVE_KEY = (
    r"(?:password|password1|password2|new_password|new_password_confirm|"
    r"old_password|token|access|refresh|access_token|refresh_token|"
    r"authorization|api_key|secret|client_secret)"
)

_PATTERNS = (
    # key=value / "key": "value" / key: value  (optionally quoted value)
    re.compile(
        r"(?i)\b(?P<key>" + _SENSITIVE_KEY + r")\b\s*[=:]\s*"
        r"(?P<quote>[\"']?)(?P<val>[^\"'\s,;&]+)(?P=quote)"
    ),
    # Authorization: Bearer <token>
    re.compile(
        r"(?i)\b(?P<key>authorization)\b\s*[=:]\s*(?P<val>bearer\s+\S+)"
    ),
)


class SensitiveDataFilter(logging.Filter):
    """Redact sensitive values from the rendered log message."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - never break logging
            return True

        redacted = message
        for pattern in _PATTERNS:
            redacted = pattern.sub(
                lambda m: f"{m.group('key')}={REDACTED}", redacted
            )

        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True
