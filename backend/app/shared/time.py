from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(value: datetime) -> datetime:
    """Normalize a stored timestamp to aware UTC.

    SQLite (used by the test suite) returns naive datetimes for ``DateTime(timezone=True)``
    columns, so every comparison against :func:`utcnow` must go through this helper.
    """
    return value if value.tzinfo else value.replace(tzinfo=UTC)
