"""PostgreSQL transaction and dependency primitives used by HDC services."""

from sqlalchemy import text


# The old SQLite implementation used BEGIN IMMEDIATE to serialize check-then-
# write validation.  A transaction-scoped advisory lock provides the same
# cross-worker protection on PostgreSQL without changing database files.
_WRITE_LOCK_KEY = 0x4844435f57524954  # "HDC_WRITE" in a compact integer key


def _quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def begin_write(connection):
    """Start a PostgreSQL transaction and serialize check-then-write work.

    The lock is released automatically at commit or rollback.  Callers retain
    ownership of the surrounding SQLAlchemy transaction; this function never
    commits or rolls it back.
    """
    if connection.dialect.name != 'postgresql':
        raise RuntimeError('HDC write transactions require Supabase Postgres.')
    connection.execute(
        text('SELECT pg_advisory_xact_lock(:lock_key)'),
        {'lock_key': _WRITE_LOCK_KEY},
    )


def incoming_foreign_key_reference(connection, target_table, target_id=None, excluded_tables=()):
    """Return one surviving PostgreSQL FK reference into a table.

    Catalog metadata is used instead of ORM query scopes so deleted rows and
    references hidden by application permissions cannot bypass safety checks.
    Composite keys are inspected column-by-column conservatively.
    """
    if connection.dialect.name != 'postgresql':
        raise RuntimeError('Dependency checks require Supabase Postgres.')
    rows = connection.execute(text("""
        SELECT child_ns.nspname AS child_schema,
               child.relname AS child_table,
               parent_ns.nspname AS parent_schema,
               parent.relname AS parent_table,
               child_attr.attname AS child_column,
               parent_attr.attname AS parent_column
        FROM pg_constraint AS constraint_row
        JOIN pg_class AS child ON child.oid = constraint_row.conrelid
        JOIN pg_namespace AS child_ns ON child_ns.oid = child.relnamespace
        JOIN pg_class AS parent ON parent.oid = constraint_row.confrelid
        JOIN pg_namespace AS parent_ns ON parent_ns.oid = parent.relnamespace
        JOIN LATERAL unnest(constraint_row.conkey, constraint_row.confkey)
             WITH ORDINALITY AS keys(child_attnum, parent_attnum, ordinal) ON TRUE
        JOIN pg_attribute AS child_attr
          ON child_attr.attrelid = child.oid
         AND child_attr.attnum = keys.child_attnum
        JOIN pg_attribute AS parent_attr
          ON parent_attr.attrelid = parent.oid
         AND parent_attr.attnum = keys.parent_attnum
        WHERE constraint_row.contype = 'f'
          AND parent.relname = :target_table
    """), {'target_table': target_table}).fetchall()
    excluded = set(excluded_tables)
    for row in rows:
        child_schema, child_table, parent_schema, parent_table, child_column, parent_column = row
        if child_table in excluded:
            continue
        child_name = f'{_quote(child_schema)}.{_quote(child_table)}'
        parent_name = f'{_quote(parent_schema)}.{_quote(parent_table)}'
        sql = (f'SELECT 1 FROM {child_name} AS child JOIN {parent_name} AS parent '
               f'ON child.{_quote(child_column)} = parent.{_quote(parent_column)}')
        params = {}
        if target_id is not None:
            sql += f' WHERE parent.{_quote(parent_column)} = :target_id'
            params['target_id'] = target_id
        if connection.execute(text(sql + ' LIMIT 1'), params).first():
            return child_table, child_column
    return None
