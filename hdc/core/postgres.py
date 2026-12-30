"""Supabase PostgreSQL schema healing and additive backfills.

SQLAlchemy's PostgreSQL DDL compiler is used for model tables, columns, and
indexes.  No other database backend is accepted by this module.
"""

from __future__ import annotations

import logging

from sqlalchemy import ForeignKeyConstraint, inspect as sa_inspect, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateColumn, CreateIndex

from hdc.extensions import db

log = logging.getLogger(__name__)


# Widen legacy 32-bit record identifiers without leaving foreign keys behind.
# The guard makes this safe to run on every startup and on a fresh BIGINT schema.
POSTGRES_BIGINT_ID_MIGRATION = r"""
DO $hdc$
DECLARE
    constraint_row record;
    column_row record;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND data_type = 'integer'
          AND (column_name = 'id' OR right(column_name, 3) = '_id')
    ) THEN
        RETURN;
    END IF;

    CREATE TEMP TABLE hdc_fk_backup ON COMMIT DROP AS
    SELECT con.conrelid AS table_oid, con.conname AS constraint_name,
           pg_get_constraintdef(con.oid) AS definition
    FROM pg_constraint AS con
    JOIN pg_namespace AS namespace ON namespace.oid = con.connamespace
    WHERE con.contype = 'f' AND namespace.nspname = 'public';

    FOR constraint_row IN SELECT * FROM hdc_fk_backup LOOP
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I',
                       constraint_row.table_oid::regclass,
                       constraint_row.constraint_name);
    END LOOP;

    FOR column_row IN
        SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = 'public' AND data_type = 'integer'
          AND (column_name = 'id' OR right(column_name, 3) = '_id')
    LOOP
        EXECUTE format('ALTER TABLE public.%I ALTER COLUMN %I TYPE BIGINT',
                       column_row.table_name, column_row.column_name);
    END LOOP;

    FOR constraint_row IN SELECT * FROM hdc_fk_backup LOOP
        EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I %s',
                       constraint_row.table_oid::regclass,
                       constraint_row.constraint_name, constraint_row.definition);
    END LOOP;
END
$hdc$;
"""


def is_postgres():
    return db.engine.dialect.name == 'postgresql'


def quote_identifier(value):
    return '"' + str(value).replace('"', '""') + '"'


def drop_foreign_keys(connection, tables=None):
    """Drop public FK constraints in the current transaction.

    ``tables`` optionally limits the operation to constraints touching those
    tables.  The returned definitions can be passed to
    :func:`restore_foreign_keys`; PostgreSQL rolls the DDL back if the caller
    raises before committing.
    """
    selected = set(tables) if tables is not None else None
    rows = connection.execute(text("""
        SELECT constraint_row.conname, child.relname AS table_name,
               parent.relname AS parent_table,
               pg_get_constraintdef(constraint_row.oid) AS definition
        FROM pg_constraint AS constraint_row
        JOIN pg_class AS child ON child.oid = constraint_row.conrelid
        JOIN pg_class AS parent ON parent.oid = constraint_row.confrelid
        JOIN pg_namespace AS namespace ON namespace.oid = child.relnamespace
        WHERE constraint_row.contype = 'f' AND namespace.nspname = 'public'
        ORDER BY constraint_row.oid
    """)).fetchall()
    dropped = []
    for name, table_name, parent_table, definition in rows:
        if selected is not None and table_name not in selected and parent_table not in selected:
            continue
        connection.execute(text(
            f'ALTER TABLE {quote_identifier(table_name)} DROP CONSTRAINT {quote_identifier(name)}'))
        dropped.append((name, table_name, definition))
    return dropped


def restore_foreign_keys(connection, dropped):
    """Recreate constraints returned by :func:`drop_foreign_keys`."""
    for name, table_name, definition in dropped:
        connection.execute(text(
            f'ALTER TABLE {quote_identifier(table_name)} '
            f'ADD CONSTRAINT {quote_identifier(name)} {definition}'))


def _pg_dialect():
    return postgresql.dialect()


def _create_column_sql(column):
    return str(CreateColumn(column).compile(dialect=_pg_dialect())).strip()


def _existing_columns(inspector, table_name):
    return {column['name'] for column in inspector.get_columns(table_name)}


def _ensure_model_columns(connection, inspector):
    """Add columns missing from a pre-existing Postgres table.

    Fresh databases are already complete through ``create_all``.  This path is
    for databases created by an older HDC release.  New constraints are left to
    the generated SQL migration when a table rebuild is required; additive
    columns and their foreign-key references are handled here.
    """
    for table in db.metadata.tables.values():
        if not inspector.has_table(table.name):
            try:
                table.create(connection, checkfirst=True)
            except Exception as exc:  # pragma: no cover - FK ordering on legacy DBs
                connection.rollback()
                log.warning('Could not create missing table %s automatically: %s',
                            table.name, exc)
                continue
            inspector = sa_inspect(connection)
            continue
        existing = _existing_columns(inspector, table.name)
        for column in table.columns:
            if column.name in existing:
                continue
            ddl = _create_column_sql(column)
            statement = (
                f'ALTER TABLE {quote_identifier(table.name)} '
                f'ADD COLUMN IF NOT EXISTS {ddl}'
            )
            try:
                connection.execute(text(statement))
                connection.commit()
                existing.add(column.name)
            except Exception as exc:  # pragma: no cover - depends on legacy data
                connection.rollback()
                # A non-null column without a server default cannot be added to
                # a populated table.  Leave it nullable and report the exact
                # remediation instead of silently damaging existing rows.
                log.warning('Could not add %s.%s automatically: %s',
                            table.name, column.name, exc)


def _ensure_row_level_security(connection):
    """Enable RLS on model tables that lack it (e.g. newly added models).

    The app connects as the table owner and bypasses RLS, but enabling it
    with no policies keeps anon/authenticated Data-API roles denied by
    default on tables created at runtime via ``create_all``.
    """
    rows = connection.execute(text(
        "SELECT t.tablename FROM pg_tables t "
        "JOIN pg_class c ON c.relname = t.tablename "
        "WHERE t.schemaname = 'public' AND NOT c.relrowsecurity "
        "AND t.tablename = ANY(:model_tables)"),
        {'model_tables': sorted(db.metadata.tables)}).fetchall()
    for (tablename,) in rows:
        try:
            connection.execute(text(
                f'ALTER TABLE {quote_identifier(tablename)} ENABLE ROW LEVEL SECURITY'))
            connection.commit()
        except Exception as exc:  # pragma: no cover - defensive
            connection.rollback()
            log.debug('RLS not enabled on %s: %s', tablename, exc)


def _ensure_model_indexes(connection):
    """Create ORM indexes that are absent on an upgraded Postgres database."""
    for table in db.metadata.tables.values():
        if not sa_inspect(connection).has_table(table.name):
            continue
        for index in table.indexes:
            if not index.name:
                continue
            try:
                ddl = str(CreateIndex(index, if_not_exists=True).compile(
                    dialect=_pg_dialect()))
                connection.execute(text(ddl))
                connection.commit()
            except Exception as exc:  # pragma: no cover - legacy/index variants
                connection.rollback()
                log.debug('Index %s was not created: %s', index.name, exc)


# Additional PostgreSQL indexes needed by upgraded HDC databases.  Keep this
# catalog in sync with the ORM indexes when the schema changes.
from hdc.core.postgres_indexes import POSTGRES_INDEX_STATEMENTS


# Additive backfills for upgraded databases.  They are intentionally
# best-effort because an older database may not have every optional column;
# the ORM's current schema remains the source of truth.
POSTGRES_BACKFILL_STATEMENTS = (
    "UPDATE hdc_owner_payment SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_subcontract_payment SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_subcontract_payment SET entry_type = COALESCE(NULLIF(entry_type, ''), 'payment')",
    "UPDATE hdc_labour_ledger SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_expense SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_purchase SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_purchase SET entry_type = COALESCE(NULLIF(entry_type, ''), 'purchase')",
    "UPDATE hdc_material_usage SET activity_at = COALESCE(activity_at, created_at, CAST(used_at AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_attendance SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_time_entry SET activity_at = COALESCE(activity_at, check_in, created_at)",
    "UPDATE hdc_time_entry SET is_void = COALESCE(is_void, FALSE)",
    "UPDATE hdc_labour_ledger SET is_void = COALESCE(is_void, FALSE)",
    "UPDATE hdc_subcontractor SET work_done_percentage = COALESCE(work_done_percentage, 0)",
    "UPDATE hdc_subcontractor SET subcontractor_code = COALESCE(NULLIF(subcontractor_code, ''), 'SUB-' || LPAD(id::text, 4, '0'))",
    "UPDATE hdc_stage SET execution_mode = COALESCE(NULLIF(execution_mode, ''), 'company')",
    "UPDATE hdc_subcontract_attendance SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_subcontract_labour_attendance SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_subcontract_labour_attendance SET updated_at = COALESCE(updated_at, activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_subcontract_labour_attendance SET total_labour_paid = COALESCE(total_labour_paid, 0)",
    "UPDATE hdc_subcontract_labour_attendance SET wage_rate = COALESCE(wage_rate, 0)",
    "UPDATE hdc_subcontract_labour_attendance SET labour_count = COALESCE(labour_count, 0)",
    "UPDATE hdc_subcontract_labour_attendance SET attendance_status = COALESCE(NULLIF(attendance_status, ''), CASE WHEN COALESCE(labour_count, 0) > 0 THEN 'Present' ELSE 'Absent' END)",
    "UPDATE hdc_subcontract_labour_attendance SET working_hours = COALESCE(working_hours, 0)",
    "UPDATE hdc_subcontract_labour_attendance SET overtime_hours = COALESCE(overtime_hours, 0)",
    "UPDATE hdc_subcontract_labour_payment SET activity_at = COALESCE(activity_at, created_at, CAST(date AS timestamp) + INTERVAL '12 hours')",
    "UPDATE hdc_tool_rental_payment SET is_void = COALESCE(is_void, FALSE)",
    "UPDATE hdc_tool_rental SET total_discount = COALESCE(total_discount, 0)",
    "UPDATE hdc_tool_rental_payment SET discount = COALESCE(discount, 0)",
)


def _run_best_effort(connection, statements, label):
    for statement in statements:
        try:
            connection.execute(text(statement))
            connection.commit()
        except Exception as exc:  # pragma: no cover - depends on legacy schema
            connection.rollback()
            log.debug('%s skipped (%s): %s', label, statement.split()[2] if len(statement.split()) > 2 else statement, exc)


def ensure_postgres_schema():
    """Create/heal the complete ORM schema on a PostgreSQL engine."""
    if not is_postgres():
        raise RuntimeError('Schema healing requires Supabase Postgres.')
    # Importing hdc.models ensures every domain table is in metadata, including
    # tables that are only used by a route and not by bootstrap directly.
    import hdc.models  # noqa: F401
    # SQLAlchemy's use_alter emits FK constraints after all tables exist.  This
    # is essential for intentional project/stage/subcontractor cycles.
    foreign_keys = [fk for table in db.metadata.tables.values() for fk in table.foreign_keys]
    constraints = [constraint for table in db.metadata.tables.values()
                   for constraint in table.constraints
                   if isinstance(constraint, ForeignKeyConstraint)]
    previous = ([(fk, fk.use_alter) for fk in foreign_keys]
                + [(constraint, constraint.use_alter) for constraint in constraints])
    try:
        for fk in foreign_keys:
            fk.use_alter = True
        for constraint in constraints:
            constraint.use_alter = True
        db.metadata.create_all(db.engine, checkfirst=True)
    finally:
        for item, value in previous:
            item.use_alter = value
    with db.engine.connect() as connection:
        # psycopg treats percent signs as placeholder markers even inside a
        # PL/pgSQL string; double them only for the driver, not in the .sql file.
        connection.exec_driver_sql(POSTGRES_BIGINT_ID_MIGRATION.replace('%', '%%'))
        connection.commit()
        _ensure_model_columns(connection, sa_inspect(connection))
        _ensure_model_indexes(connection)
        _ensure_row_level_security(connection)
        _run_best_effort(connection, POSTGRES_INDEX_STATEMENTS, 'Postgres index')
        _run_best_effort(connection, POSTGRES_BACKFILL_STATEMENTS, 'Postgres backfill')
    # The runtime flag table is not represented by an older raw DDL script on
    # some installations; create it explicitly as well.
    from hdc.models.core import RuntimeFlag
    RuntimeFlag.__table__.create(db.engine, checkfirst=True)


def ensure_additive_column(table_name, column_name):
    """Postgres counterpart used by legacy service-level schema hooks."""
    if not is_postgres():
        raise RuntimeError('Schema healing requires Supabase Postgres.')
    table = db.metadata.tables.get(table_name)
    if table is None or column_name not in table.c:
        return False
    column = table.c[column_name]
    with db.engine.connect() as connection:
        if column_name in _existing_columns(sa_inspect(connection), table_name):
            return False
        try:
            connection.execute(text(
                f'ALTER TABLE {quote_identifier(table_name)} '
                f'ADD COLUMN IF NOT EXISTS {_create_column_sql(column)}'))
            connection.commit()
            return True
        except Exception:
            connection.rollback()
            return False

_ADDITIVE_HEALED_DATABASES = set()


def _database_key():
    url = db.engine.url
    return (url.host or '', url.port or 0, url.database or '')


def ensure_additive_schema_once():
    """Additively heal an existing database, once per process per database.

    Existing deployments do not re-run the full bootstrap healing (the
    lightweight startup path only hand-patches a few known columns), so
    columns, tables and indexes added by later releases stayed missing in
    production and their pages failed with ``UndefinedColumn`` (HTTP 500)
    while fresh installs worked.  This runs the same additive column/index
    healing as :func:`ensure_postgres_schema` — minus the one-time BIGINT
    rewrite and data backfills — so an upgraded database converges to the
    ORM schema on the first request of each process.  Best-effort: failures
    are logged and the database is left unmarked, so the next request
    retries instead of the failure taking the whole app down.
    """
    if not is_postgres():
        return False
    key = _database_key()
    if key in _ADDITIVE_HEALED_DATABASES:
        return False
    # Mark first so concurrent first-requests do not stampede the DDL;
    # ADD COLUMN IF NOT EXISTS makes a rare double-run harmless anyway.
    _ADDITIVE_HEALED_DATABASES.add(key)
    try:
        import hdc.models  # noqa: F401  (ensure metadata is complete)
        with db.engine.connect() as connection:
            _ensure_model_columns(connection, sa_inspect(connection))
            _ensure_model_indexes(connection)
    except Exception as exc:  # pragma: no cover - depends on legacy schema
        _ADDITIVE_HEALED_DATABASES.discard(key)
        log.error('Additive schema heal failed (will retry next request): %s', exc)
        return False
    return True
