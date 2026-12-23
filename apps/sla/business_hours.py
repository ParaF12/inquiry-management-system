"""Business-hours arithmetic used to compute SLA deadlines.

SLA deadlines are *not* simple ``start + timedelta`` values when a policy runs
on a working calendar: the clock only advances inside the configured working
windows and stands still on holidays. This module implements that arithmetic as
pure functions (no database access) so it is cheap to unit-test exhaustively.

All inputs and outputs are timezone-aware. The calendar's own timezone decides
what "09:00" means; the result is returned as an aware ``datetime`` in that
timezone (Django stores it as UTC regardless, so no information is lost).
"""

from datetime import date, datetime, time, timedelta

try:  # Python 3.9+
    from zoneinfo import ZoneInfo
except ImportError:  # Python 3.8 (backports.zoneinfo is installed)
    from backports.zoneinfo import ZoneInfo

from django.utils import timezone as django_timezone

#: Fallback timezone name when a calendar has none (or an invalid one).
DEFAULT_TZ = "UTC"

#: Hard bound so a pathological calendar (e.g. no reachable window) can never
#: make the computation loop forever.
MAX_DAYS = 366 * 5


def parse_hhmm(value):
    """Parse ``"HH:MM"`` / ``"HH:MM:SS"`` into a :class:`datetime.time`.

    Returns ``None`` for anything unparseable so a malformed schedule entry is
    skipped rather than raising deep inside deadline computation.
    """
    if isinstance(value, time):
        return value
    if not value:
        return None
    parts = str(value).split(":")
    try:
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0
        second = int(parts[2]) if len(parts) > 2 else 0
    except (TypeError, ValueError):
        return None
    return time(hour % 24, minute % 60, second % 60)


def resolve_timezone(name):
    """Return a ``tzinfo`` for ``name`` (falling back to UTC when unknown)."""
    try:
        return ZoneInfo(name or DEFAULT_TZ)
    except Exception:
        return ZoneInfo(DEFAULT_TZ)


def normalize_windows(schedule):
    """Turn a raw schedule into ``{weekday: [(start, end), …]}``.

    ``schedule`` is a list of ``{"weekday": 0-6, "start": "HH:MM", "end":
    "HH:MM"}`` entries (Monday = 0). Malformed entries are dropped; each
    weekday's windows are sorted.
    """
    windows = {}
    for item in schedule or []:
        if not isinstance(item, dict):
            continue
        try:
            weekday = int(item.get("weekday"))
        except (TypeError, ValueError):
            continue
        if weekday < 0 or weekday > 6:
            continue
        start = parse_hhmm(item.get("start"))
        end = parse_hhmm(item.get("end"))
        if start is None or end is None or end <= start:
            continue
        windows.setdefault(weekday, []).append((start, end))
    for weekday in windows:
        windows[weekday].sort()
    return windows


def normalize_holidays(entries):
    """Turn raw holiday entries into a set of :class:`datetime.date`."""
    dates = set()
    for item in entries or []:
        raw = item.get("date") if isinstance(item, dict) else item
        if not raw:
            continue
        try:
            dates.add(
                raw if isinstance(raw, date) else date.fromisoformat(str(raw))
            )
        except (TypeError, ValueError):
            continue
    return dates


def _combine(day: date, at: time, tzinfo) -> datetime:
    return datetime.combine(day, at).replace(tzinfo=tzinfo)


def _aware(value: datetime, tzinfo) -> datetime:
    if django_timezone.is_naive(value):
        value = value.replace(tzinfo=tzinfo)
    return value.astimezone(tzinfo)


def business_minutes_between(start, end, *, windows=None, holidays=None, tz=None) -> int:
    """Count the business minutes between ``start`` and ``end`` (inclusive).

    The mirror of :func:`add_business_minutes`: it answers "how much working
    time actually elapsed / remains between these two instants?". Used to move
    SLA deadlines forward by exactly the working time lost while an instance was
    paused (see ``services.resume_sla``).

    * Empty ``windows`` means 24×7, so the raw wall-clock duration is returned.
    * Holidays and non-working weekdays contribute nothing.
    """
    if start is None or end is None:
        return 0

    tzinfo = tz or ZoneInfo(DEFAULT_TZ)
    start = _aware(start, tzinfo)
    end = _aware(end, tzinfo)
    if end <= start:
        return 0

    if not windows:
        return int((end - start).total_seconds() // 60)

    holidays = holidays or set()
    total = 0
    day = start.date()
    last_day = end.date()
    guard = 0
    while day <= last_day:
        guard += 1
        if guard > MAX_DAYS:  # pragma: no cover - defensive
            break
        if day not in holidays:
            for start_at, end_at in windows.get(day.weekday(), []):
                window_start = _combine(day, start_at, tzinfo)
                window_end = _combine(day, end_at, tzinfo)
                segment_start = max(start, window_start)
                segment_end = min(end, window_end)
                if segment_end > segment_start:
                    total += int((segment_end - segment_start).total_seconds() // 60)
        day += timedelta(days=1)
    return total


def add_business_minutes(start, minutes, *, windows=None, holidays=None, tz=None):
    """Return the instant ``minutes`` business minutes after ``start``.

    * Empty ``windows`` means "no working hours configured" → the clock runs
      24×7, so the result is simply ``start + minutes``.
    * Working days with no window (or listed in ``holidays``) contribute
      nothing — the clock advances to the next working window.
    """
    if start is None:
        return None
    if minutes is None or minutes <= 0:
        return start

    tzinfo = tz or ZoneInfo(DEFAULT_TZ)
    if django_timezone.is_naive(start):
        start = start.replace(tzinfo=tzinfo)
    current = start.astimezone(tzinfo)

    if not windows:
        return current + timedelta(minutes=minutes)

    holidays = holidays or set()
    remaining = minutes
    guard = 0
    while remaining > 0:
        guard += 1
        if guard > MAX_DAYS:  # pragma: no cover - defensive
            return current + timedelta(minutes=remaining)

        day = current.date()
        day_windows = [] if day in holidays else windows.get(day.weekday(), [])

        for start_at, end_at in day_windows:
            window_start = _combine(day, start_at, tzinfo)
            window_end = _combine(day, end_at, tzinfo)
            if window_end <= current:
                continue  # already past this window
            segment_start = max(current, window_start)
            if segment_start >= window_end:
                continue
            available = int((window_end - segment_start).total_seconds() // 60)
            if available >= remaining:
                return segment_start + timedelta(minutes=remaining)
            remaining -= available
            current = window_end

        # Nothing left today: jump to the start of the next day.
        current = _combine(day + timedelta(days=1), time(0, 0), tzinfo)

    return current  # pragma: no cover - loop always returns above
