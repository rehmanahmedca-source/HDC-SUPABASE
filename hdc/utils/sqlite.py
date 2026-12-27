"""Database transaction and dependency primitives with SQLite/Postgres support."""

from sqlalchemy import text


def begin_sqlite_write(connection):
    """Reserve the writer before check-then-write validation on SQLite.

    Python sqlite3 legacy transaction mode does not BEGIN on SELECT. Two workers
    can therefore both approve the same balance/key before either starts writing.
    BEGIN IMMEDIATE makes the second worker wait and read committed state.
    Postgres already starts a transaction on first use and provides row/table
    locking through its normal isolation level, so this helper is a no-op there.
    Call before business reads. An existing write transaction remains owned by
    its caller; this helper never commits or discards pending work.
    """
    if connection.dialect.name == 'sqlite':
        driver = connection.connection.driver_connection
        if not driver.in_transaction:
            connection.exec_driver_sql('BEGIN IMMEDIATE')


def _quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def _incoming_foreign_key_reference_sqlite(connection, target_table, target_id, excluded_tables):
    tables = [r[0] for r in connection.exec_driver_sql(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    excluded = set(excluded_tables)
    for table in tables:
        if table in excluded:
            continue
        for fk in connection.exec_driver_sql('PRAGMA foreign_key_list(' + _quote(table) + ')'):
            if fk[2] != target_table:
                continue
            column, parent = fk[3], fk[4] or 'id'
            sql = (f'SELECT 1 FROM {_quote(table)} AS child JOIN {_quote(target_table)} AS parent '
                   f'ON child.{_quote(column)} = parent.{_quote(parent)}')
            params = ()
            if target_id is not None:
                sql += ' WHERE parent."id" = ?'
                params = (target_id,)
            if connection.exec_driver_sql(sql + ' LIMIT 1', params).first():
                return table, column
    return None


def _incoming_foreign_key_reference_postgres(connection, target_table, target_id, excluded_tables):
    """Find FK references through pg_catalog, including composite keys."""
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
        # Include the schema in the SQL identifier, while returning the same
        # (table, column) shape callers have always used.
        child_name = f'{_quote(child_schema)}.{_quote(child_table)}'
        parent_name = f'{_quote(parent_schema)}.{_quote(parent_table)}'
        sql = (f'SELECT 1 FROM {child_name} AS child JOIN {parent_name} AS parent '
               f'ON child.{_quote(child_column)} = parent.{_quote(parent_column)}')
        params = {}
        if target_id is not None:
            # The existing application contract targets hdc_* integer id PKs.
            # Use the actual parent column when it is not the conventional id.
            parent_key = parent_column if parent_column != 'id' else 'id'
            sql += f' WHERE parent.{_quote(parent_key)} = :target_id'
            params['target_id'] = target_id
        if connection.execute(text(sql + ' LIMIT 1'), params).first():
            return child_table, child_column
    return None


def incoming_foreign_key_reference(connection, target_table, target_id=None, excluded_tables=()):
    """Return one surviving FK reference into a table, bypassing ORM scopes.

    SQLite identifiers come from ``sqlite_master`` and are quoted.  Postgres
    identifiers come from ``pg_constraint``/``pg_class`` and are quoted too.
    Composite foreign keys are checked column-by-column conservatively (possible
    false positives), matching the original safety behaviour.
    """
    if connection.dialect.name == 'sqlite':
        return _incoming_foreign_key_reference_sqlite(
            connection, target_table, target_id, excluded_tables)
    if connection.dialect.name == 'postgresql':
        return _incoming_foreign_key_reference_postgres(
            connection, target_table, target_id, excluded_tables)
    raise RuntimeError('Dependency checks require SQLite or PostgreSQL.')
