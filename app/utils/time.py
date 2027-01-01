"""Single UTC clock helper for the whole application.

``utcnow()`` returns a timezone-aware UTC datetime. Database columns store
naive UTC datetimes because SQLite does not keep ``tzinfo``, so ``utcnow_naive()``
is the one conversion used by model defaults and services. Tests can replace
this module's functions or pass an explicit clock where supported.
"""

from datetime import datetime, timezone

UTC = timezone.utc


def utcnow():
    """Current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def utcnow_naive():
    """Current UTC time in the naive form stored in database columns."""
    return utcnow().replace(tzinfo=None)
