"""Minimal JSON1 shim for SQLite builds that ship without the JSON1 extension.

Django's SQLite backend relies on SQLite's JSON1 functions (``JSON()``,
``JSON_VALID()``, ``JSON_EXTRACT()``, ``JSON_TYPE()``, ...) to support
``models.JSONField``: it probes for ``JSON()`` to decide ``supports_json_field``
and emits a ``JSON_VALID("col")`` check constraint on every JSON column. When
the bundled SQLite is compiled *without* JSON1 the project fails system checks
(``fields.E180``) and cannot apply migrations on the SQLite fallback.

PostgreSQL — the system of record — supports JSON/JSONB natively and is never
affected by this module. To keep local development and CI runnable without a
Postgres server, this module registers pure-Python equivalents of the handful of
JSON1 functions Django needs, and only on SQLite connections that are missing
the native ones.

This is a *development convenience*, not an isolation control: tenant isolation
never relies on it. See ``docs/tenant-isolation.md``.
"""

import json
from typing import Any, Dict, List, Optional, Tuple

from django.db.backends.signals import connection_created

_MISSING = object()

# SQLite JSON path token markers.
_KEY = "key"
_INDEX = "index"
_INDEX_FROM_END = "index_from_end"


def _decode(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8")
    return value


def _sqlite_type_name(value: Any) -> str:
    """Map a Python value to SQLite's ``json_type()`` label."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "real"
    if isinstance(value, str):
        return "text"
    if isinstance(value, (list, tuple)):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "text"


def _load(document: Any) -> Any:
    """Parse a JSON document, returning ``_MISSING`` when it is not valid."""
    document = _decode(document)
    if not isinstance(document, str):
        return _MISSING
    try:
        return json.loads(document)
    except ValueError:
        return _MISSING


def _parse_path(path: Any) -> List[Tuple[str, Any]]:
    """Parse an SQLite JSON path (``$.a.b[0]``) into a list of tokens."""
    path = _decode(path)
    if not isinstance(path, str) or not path.startswith("$"):
        raise ValueError("malformed JSON path: %r" % (path,))
    tokens: List[Tuple[str, Any]] = []
    index = 1
    length = len(path)
    while index < length:
        char = path[index]
        if char == ".":
            index += 1
            if index < length and path[index] == '"':
                end = path.find('"', index + 1)
                if end == -1:
                    raise ValueError("unterminated quoted key in JSON path")
                tokens.append((_KEY, path[index + 1 : end]))
                index = end + 1
            else:
                end = index
                while end < length and path[end] not in ".[":
                    end += 1
                tokens.append((_KEY, path[index:end]))
                index = end
        elif char == "[":
            end = path.find("]", index)
            if end == -1:
                raise ValueError("unterminated bracket in JSON path")
            inner = path[index + 1 : end].strip()
            if inner[:1] in ("'", '"') and inner[-1:] == inner[:1]:
                tokens.append((_KEY, inner[1:-1]))
            elif inner.startswith("#-"):
                tokens.append((_INDEX_FROM_END, int(inner[2:])))
            else:
                tokens.append((_INDEX, int(inner)))
            index = end + 1
        else:
            raise ValueError("malformed JSON path: %r" % (path,))
    return tokens


def _resolve(document: Any, tokens: List[Tuple[str, Any]]) -> Any:
    """Walk ``tokens`` through ``document``; returns ``_MISSING`` if absent."""
    current = document
    for kind, value in tokens:
        if kind == _KEY:
            if isinstance(current, dict) and value in current:
                current = current[value]
            else:
                return _MISSING
        elif kind == _INDEX:
            if isinstance(current, (list, tuple)) and -len(current) <= value < len(current):
                current = current[value]
            else:
                return _MISSING
        else:  # _INDEX_FROM_END
            if isinstance(current, (list, tuple)) and 0 < value <= len(current):
                current = current[-value]
            else:
                return _MISSING
    return current


def _to_sql_value(value: Any) -> Any:
    """Convert an extracted JSON value to the SQL value SQLite would return."""
    if value is _MISSING or value is None:
        return None
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float, str)):
        return value
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _json(document: Any) -> Any:
    """SQLite ``json(X)`` — validate and minify a JSON document."""
    document = _decode(document)
    if not isinstance(document, str):
        raise ValueError("malformed JSON")
    return json.dumps(json.loads(document), separators=(",", ":"), ensure_ascii=False)


def _json_valid(document: Any, *_flags: Any) -> Any:
    """SQLite ``json_valid(X)`` — 1 when ``X`` is well-formed JSON, else 0."""
    document = _decode(document)
    if document is None:
        return None
    if isinstance(document, bool):
        return 0
    if isinstance(document, (int, float)):
        return 1
    if not isinstance(document, str):
        return 0
    return 1 if _load(document) is not _MISSING else 0


def _json_quote(value: Any) -> Any:
    """SQLite ``json_quote(X)`` — JSON representation of an SQL value."""
    return json.dumps(_decode(value), ensure_ascii=False)


def _json_type(document: Any, path: Optional[Any] = None) -> Any:
    """SQLite ``json_type(X[, path])`` — the JSON type name at ``path``."""
    parsed = _load(document)
    if parsed is _MISSING:
        return None
    if path is not None:
        parsed = _resolve(parsed, _parse_path(path))
        if parsed is _MISSING:
            return None
    return _sqlite_type_name(parsed)


def _json_extract(document: Any, *paths: Any) -> Any:
    """SQLite ``json_extract(X, path, ...)`` — SQL value(s) at ``path``."""
    if document is None or not paths:
        return None
    parsed = _load(document)
    if parsed is _MISSING:
        return None
    results = [_to_sql_value(_resolve(parsed, _parse_path(path))) for path in paths]
    if len(results) == 1:
        return results[0]
    return json.dumps(results, separators=(",", ":"), ensure_ascii=False)


def _json_array_length(document: Any, path: Optional[Any] = None) -> Any:
    """SQLite ``json_array_length(X[, path])``."""
    parsed = _load(document)
    if parsed is _MISSING:
        return None
    if path is not None:
        parsed = _resolve(parsed, _parse_path(path))
        if parsed is _MISSING:
            return None
    return len(parsed) if isinstance(parsed, (list, tuple, str, dict)) else 0


def _json_array(*values: Any) -> Any:
    """SQLite ``json_array(...)``."""
    return json.dumps(
        [_decode(value) for value in values], separators=(",", ":"), ensure_ascii=False
    )


def _json_object(*args: Any) -> Any:
    """SQLite ``json_object(key, value, ...)``."""
    if len(args) % 2:
        raise ValueError("json_object() requires an even number of arguments")
    result: Dict[str, Any] = {}
    for index in range(0, len(args), 2):
        key = _decode(args[index])
        result[str(key)] = _decode(args[index + 1])
    return json.dumps(result, separators=(",", ":"), ensure_ascii=False)


# (SQL function name, arity (-1 = variadic), implementation)
_JSON1_FUNCTIONS = (
    ("JSON", 1, _json),
    ("JSON_VALID", 1, _json_valid),
    ("JSON_QUOTE", 1, _json_quote),
    ("JSON_TYPE", -1, _json_type),
    ("JSON_EXTRACT", -1, _json_extract),
    ("JSON_ARRAY_LENGTH", -1, _json_array_length),
    ("JSON_ARRAY", -1, _json_array),
    ("JSON_OBJECT", -1, _json_object),
)


def _has_native_json1(raw_connection) -> bool:
    """True when the raw SQLite connection already exposes the JSON1 module."""
    try:
        raw_connection.execute("SELECT JSON('{}')")
    except Exception:
        return False
    return True


def register_sqlite_json1(sender, connection, **kwargs) -> None:
    """``connection_created`` receiver: backfill JSON1 on plain SQLite builds."""
    if connection.vendor != "sqlite":
        return
    raw_connection = connection.connection
    if raw_connection is None or _has_native_json1(raw_connection):
        return
    for name, arity, implementation in _JSON1_FUNCTIONS:
        raw_connection.create_function(name, arity, implementation)


def install() -> None:
    """Connect the shim receiver (idempotent)."""
    connection_created.connect(
        register_sqlite_json1,
        dispatch_uid="common.sqlite_json1.register",
    )
