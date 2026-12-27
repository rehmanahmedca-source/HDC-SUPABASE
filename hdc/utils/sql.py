"""Small SQL expression helpers shared by portable application queries."""

from sqlalchemy import Date, cast, func


def sql_date(column, dialect=None):
    """Return a calendar-date expression for SQLite and PostgreSQL.

    PostgreSQL can cast a timestamp directly to ``DATE``. SQLite has no real
    DATE storage type and its numeric ``CAST(... AS DATE)`` returns the year,
    so its ``date()`` function is required to preserve the existing reports.
    ``dialect`` is an optional explicit dialect name for isolated SQL tests.
    """
    from hdc.extensions import db

    dialect = dialect or db.engine.dialect.name
    if dialect == 'postgresql':
        return cast(column, Date)
    return func.date(column)
