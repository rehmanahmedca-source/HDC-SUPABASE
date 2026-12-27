"""PostgreSQL schema hooks used during application startup.

The ORM metadata is the source of truth.  Supabase databases are created and
healed through SQLAlchemy's PostgreSQL DDL compiler in :mod:`hdc.core.postgres`.
"""

from hdc.core.postgres import ensure_postgres_schema


def _run_migrations():
    """Create or additively heal the complete PostgreSQL ORM schema."""
    ensure_postgres_schema()


def _ensure_table_columns_postgres(table_name, columns=None):
    """Heal one model table through the ORM/PostgreSQL schema path.

    ``columns`` remains in the signature for older service callers, but raw
    backend-specific column DDL is never accepted or executed.
    """
    ensure_postgres_schema()


def _ensure_timeentry_unique_indexes():
    ensure_postgres_schema()


def _ensure_timeentry_attendance_day_schema():
    ensure_postgres_schema()


def _ensure_runtime_flags_table():
    ensure_postgres_schema()


def _ensure_purchase_v2_schema():
    ensure_postgres_schema()


def _ensure_material_category_schema():
    ensure_postgres_schema()


def _ensure_owner_payment_void_schema():
    ensure_postgres_schema()


def _ensure_accounts_schema():
    ensure_postgres_schema()


def _ensure_party_category_schema():
    ensure_postgres_schema()


def _ensure_project_party_schema():
    ensure_postgres_schema()


def _ensure_cashflow_schema():
    ensure_postgres_schema()


def _ensure_loan_schema():
    ensure_postgres_schema()


def _ensure_account_intent_schema():
    ensure_postgres_schema()


def _ensure_tool_rental_schema():
    ensure_postgres_schema()


def _ensure_shared_expense_schema():
    ensure_postgres_schema()
