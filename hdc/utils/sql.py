"""Small SQL expression helpers for the Supabase Postgres backend."""

from sqlalchemy import Date, cast


def sql_date(column, dialect=None):
    """Return a PostgreSQL calendar-date expression.

    PostgreSQL can cast a timestamp directly to ``DATE``.  A non-PostgreSQL
    dialect is rejected rather than silently producing backend-specific SQL.
    """
    if dialect is not None and str(dialect).lower() != 'postgresql':
        raise RuntimeError('sql_date supports Supabase Postgres only.')
    return cast(column, Date)
