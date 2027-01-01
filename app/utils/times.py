"""Tehran-time helpers shared by the evaluation features.

The database stores naive UTC datetimes because SQLite does not preserve
``tzinfo``. Everything that reasons about "now" works on timezone-aware UTC
values from this module, and administrators/students see Asia/Tehran
wall-clock time rendered as Jalali.
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import jdatetime

from app.utils.time import utcnow


TEHRAN = ZoneInfo("Asia/Tehran")
UTC = timezone.utc

HOURS = tuple(range(24))
MINUTES = tuple(range(0, 60, 5))


def utc_now():
    """Current time as a timezone-aware UTC datetime (delegates to utils.time)."""
    return utcnow()


def utc_now_naive():
    """Current UTC time in the naive form used for database columns."""
    return utc_now().replace(tzinfo=None)


def as_utc(value):
    """Return ``value`` as a timezone-aware UTC datetime.

    Naive values are assumed to be the stored UTC form; aware values are
    converted. ``None`` stays ``None`` so callers can keep helpers total.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def to_storage(value):
    """Convert an aware datetime to the naive UTC form stored in the database."""
    if value is None:
        return None
    return as_utc(value).replace(tzinfo=None)


def tehran_now():
    """Current time as a timezone-aware Asia/Tehran datetime."""
    return utc_now().astimezone(TEHRAN)


def to_tehran(value):
    """Convert a stored (naive UTC) or aware datetime to Asia/Tehran time."""
    utc_value = as_utc(value)
    return None if utc_value is None else utc_value.astimezone(TEHRAN)


def tehran_to_storage(gregorian_date, hour, minute):
    """Combine a Gregorian date and Tehran wall-clock time into stored UTC."""
    local = datetime(
        gregorian_date.year,
        gregorian_date.month,
        gregorian_date.day,
        int(hour),
        int(minute),
        tzinfo=TEHRAN,
    )
    return to_storage(local)


def tehran_parts(value):
    """Return ``(year, month, day, hour, minute)`` Jalali parts in Tehran time."""
    if value is None:
        return ("", "", "", "", "")
    local = to_tehran(value)
    jalali = jdatetime.datetime.fromgregorian(datetime=local)
    return (jalali.year, jalali.month, jalali.day, local.hour, local.minute)


def format_tehran(value):
    """Render a stored datetime as ``YYYY/MM/DD HH:MM`` Jalali in Tehran time."""
    if value is None:
        return "—"
    local = to_tehran(value)
    jalali = jdatetime.datetime.fromgregorian(datetime=local)
    return f"{jalali.strftime('%Y/%m/%d')} {local.hour:02d}:{local.minute:02d}"
