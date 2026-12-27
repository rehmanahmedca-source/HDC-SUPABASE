#!/usr/bin/env python3
"""Copy an HDC SQLite database into an empty Supabase Postgres database.

This is an explicit migration tool, not part of normal app startup.  It requires
`supabase/schema.sql` to have been applied first and refuses a non-empty target.
Foreign keys are dropped and recreated inside one transaction so cyclic HDC
references can be copied in any order; a failure rolls back both data and DDL.

Auth users are deliberately not copied.  Create/link Supabase Auth identities
and reset their passwords using the setup guide.  Use --files to copy drawings,
tool photos, and existing backup ZIPs to their private Storage buckets as well.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import Boolean, Date, DateTime, create_engine, text

import hdc.models  # noqa: F401
from hdc.config import BASE_DIR, normalize_database_url
from hdc.extensions import db


def quote(value):
    return '"' + str(value).replace('"', '""') + '"'


def convert_value(column, value):
    if value is None:
        return None
    if isinstance(column.type, DateTime) and not isinstance(value, datetime):
        raw = str(value).strip()
        for fmt in ('%Y-%m-%d %H:%M:%S.%f', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d'):
            try:
                return datetime.strptime(raw, fmt)
            except ValueError:
                pass
        try:
            # HDC stores naive Pakistan wall-clock values.  Do not silently
            # convert a migrated timestamp to a different timezone.
            return datetime.fromisoformat(raw.replace('Z', '+00:00')).replace(tzinfo=None)
        except ValueError:
            raise ValueError(f'Cannot convert {raw!r} to DateTime for {column.name}')
    if isinstance(column.type, Date) and not isinstance(column.type, DateTime) and not isinstance(value, date):
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError as exc:
            raise ValueError(f'Cannot convert {value!r} to Date for {column.name}') from exc
    if isinstance(column.type, Boolean) and not isinstance(value, bool):
        if isinstance(value, (int, float)):
            return bool(value)
        return str(value).strip().lower() in ('1', 'true', 'yes', 'on')
    return value


def source_connection(path):
    uri = Path(path).resolve().as_uri() + '?mode=ro'
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def columns_to_copy(table, source_columns):
    """Return source-backed target columns, excluding local credential material.

    Supabase Auth owns passwords after migration.  In particular, do not copy
    the legacy one-way hash or the reversible local password vault into the
    new database; both columns are nullable for hybrid/local compatibility.
    """
    columns = [column for column in table.columns if column.name in source_columns]
    if table.name == 'hdc_user':
        columns = [column for column in columns
                   if column.name not in ('password_hash', 'password_vault')]
    return columns


_MISSING = object()


def _python_default(column):
    """Return a Python-side column default, or ``_MISSING``.

    SQLAlchemy's client-side defaults are not emitted as Postgres server
    defaults.  Legacy SQLite files can therefore omit a non-null column even
    though the ORM knows how to populate it.  Scalar and zero-argument
    callable defaults are safe to reproduce during an explicit migration;
    SQL expressions are left to the database instead of being evaluated here.
    """
    default = column.default
    if default is None:
        return _MISSING
    if getattr(default, 'is_callable', False):
        try:
            # SQLAlchemy wraps Python callables with an optional insertion
            # context argument.  A plain callable may instead take no args.
            try:
                return default.arg(None)
            except TypeError:
                return default.arg()
        except Exception as exc:
            raise ValueError(f'Cannot evaluate default for {column.table.name}.{column.name}: {exc}') from exc
    if getattr(default, 'is_scalar', False):
        return default.arg
    return _MISSING


def _credential_columns(table):
    return {'password_hash', 'password_vault'} if table.name == 'hdc_user' else set()


def migration_columns_to_copy(table, source_columns):
    """Return source columns plus target defaults needed by old SQLite files.

    ``columns_to_copy`` remains the simple source-backed view used by callers
    and tests.  This migration-specific view also includes a target column
    when it is absent from the source but has a Python-side default.  Required
    columns without any default are rejected before any target rows are copied.
    """
    columns = list(columns_to_copy(table, source_columns))
    included = {column.name for column in columns}
    excluded = _credential_columns(table)
    for column in table.columns:
        if column.name in included or column.name in excluded:
            continue
        if column.server_default is not None:
            continue
        if _python_default(column) is not _MISSING:
            columns.append(column)
            included.add(column.name)
    return columns


def _check_required_legacy_columns(table, source_columns):
    excluded = _credential_columns(table)
    missing = []
    for column in table.columns:
        if column.primary_key or column.name in source_columns or column.name in excluded:
            continue
        if column.nullable or column.server_default is not None:
            continue
        if _python_default(column) is _MISSING:
            missing.append(f'{table.name}.{column.name}')
    if missing:
        raise ValueError(
            'SQLite source is missing required target columns without defaults: '
            + ', '.join(missing) + '. Add/backfill them in the source before migrating.')


def migration_value(column, source_row, source_columns):
    """Convert one source value and apply only necessary legacy defaults."""
    present = column.name in source_columns
    value = source_row[column.name] if present else None
    if value is None and not present:
        default = _python_default(column)
        if default is not _MISSING:
            value = default
    elif value is None and not column.nullable:
        default = _python_default(column)
        if default is not _MISSING:
            value = default
        elif column.server_default is None:
            row_id = source_row['id'] if 'id' in source_row.keys() else '?'
            raise ValueError(
                f'NULL required value in {column.table.name}.{column.name} '
                f'(row id={row_id}); backfill the SQLite source before migrating.')
    return convert_value(column, value)


def drop_foreign_keys(connection):
    rows = connection.execute(text("""
        SELECT constraint_row.conname, child.relname AS table_name,
               pg_get_constraintdef(constraint_row.oid) AS definition
        FROM pg_constraint AS constraint_row
        JOIN pg_class AS child ON child.oid = constraint_row.conrelid
        JOIN pg_namespace AS namespace ON namespace.oid = child.relnamespace
        WHERE constraint_row.contype = 'f' AND namespace.nspname = 'public'
    """)).fetchall()
    dropped = []
    for name, table_name, definition in rows:
        if table_name not in db.metadata.tables:
            continue
        connection.execute(text(
            f'ALTER TABLE {quote(table_name)} DROP CONSTRAINT {quote(name)}'))
        dropped.append((name, table_name, definition))
    return dropped


def restore_foreign_keys(connection, dropped):
    for name, table_name, definition in dropped:
        connection.execute(text(
            f'ALTER TABLE {quote(table_name)} ADD CONSTRAINT {quote(name)} {definition}'))


def reset_sequences(connection):
    for table in db.metadata.tables.values():
        if 'id' not in table.c:
            continue
        sequence = connection.execute(text(
            "SELECT pg_get_serial_sequence(:table_name, 'id')"),
            {'table_name': f'public.{table.name}'}).scalar()
        if not sequence:
            continue
        connection.execute(text(
            f'SELECT setval(pg_get_serial_sequence(:table_name, \'id\'), '
            f'COALESCE(MAX(id), 1), COUNT(*) > 0) FROM {quote(table.name)}'),
            {'table_name': f'public.{table.name}'})


def copy_database(source_path, target_url, batch_size):
    source = source_connection(source_path)
    target = create_engine(normalize_database_url(target_url), pool_pre_ping=True)
    source_tables = {row[0] for row in source.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    copied = {}
    try:
        with target.connect() as connection:
            # Refuse to merge into an existing business database.  This tool is
            # intentionally for a newly created, empty Supabase schema.
            nonempty = []
            for table in db.metadata.tables.values():
                count = connection.execute(text(f'SELECT COUNT(*) FROM {quote(table.name)}')).scalar()
                if int(count or 0):
                    nonempty.append(f'{table.name}={count}')
            if nonempty:
                raise RuntimeError('Target database is not empty: ' + ', '.join(nonempty[:8]))
            # The emptiness checks above may have opened a transaction.  Close
            # that read transaction before starting the atomic copy/DDL block.
            connection.commit()

            with connection.begin():
                dropped = drop_foreign_keys(connection)
                try:
                    for table in db.metadata.tables.values():
                        if table.name not in source_tables:
                            continue
                        source_columns = {row[1] for row in source.execute(
                            f'PRAGMA table_info({quote(table.name)})')}
                        # An empty legacy table needs no backfill: its missing
                        # required columns can simply remain absent until the
                        # first ORM insert supplies their Python defaults.
                        has_rows = source.execute(
                            f'SELECT 1 FROM {quote(table.name)} LIMIT 1').fetchone()
                        if has_rows is not None:
                            _check_required_legacy_columns(table, source_columns)
                        columns = migration_columns_to_copy(table, source_columns)
                        if not columns:
                            continue
                        rows = []
                        count = 0
                        for source_row in source.execute(f'SELECT * FROM {quote(table.name)}'):
                            values = {
                                column.name: migration_value(column, source_row, source_columns)
                                for column in columns
                            }
                            rows.append(values)
                            if len(rows) >= batch_size:
                                connection.execute(table.insert(), rows)
                                count += len(rows)
                                rows = []
                        if rows:
                            connection.execute(table.insert(), rows)
                            count += len(rows)
                        if count:
                            copied[table.name] = count
                    reset_sequences(connection)
                    restore_foreign_keys(connection, dropped)
                except Exception:
                    # The surrounding transaction rolls back both copied rows
                    # and dropped constraints.  Do not attempt a partial commit.
                    raise
        print(f'Copied {sum(copied.values())} rows across {len(copied)} tables.')
        for table_name, count in sorted(copied.items()):
            print(f'  {table_name}: {count}')
        print('Foreign keys restored; transaction committed.')
    finally:
        source.close()
        target.dispose()
    return copied


def copy_files(drawings_dir, photos_dir, backups_dir=None):
    from hdc.services import supabase_storage
    copied = 0
    for root, bucket_kind, prefix, content_type in (
        (drawings_dir, 'drawings', '', 'application/pdf'),
        (photos_dir, 'tool_photos', 'tool-images', 'application/octet-stream'),
        (backups_dir, 'backups', '', 'application/zip'),
    ):
        if not root or not os.path.isdir(root):
            continue
        bucket_name = supabase_storage.bucket(bucket_kind)
        for directory, _subdirs, files in os.walk(root):
            for filename in sorted(files):
                if bucket_kind == 'backups' and not filename.lower().endswith('.zip'):
                    continue
                full = os.path.join(directory, filename)
                relative = os.path.relpath(full, root).replace(os.sep, '/')
                object_name = f'{prefix}/{relative}' if prefix else relative
                with open(full, 'rb') as handle:
                    supabase_storage.upload(bucket_name, object_name, handle.read(),
                                            content_type=content_type, upsert=True)
                copied += 1
    print(f'Copied {copied} operator file(s) to Supabase Storage.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default=os.environ.get('HDC_DB_PATH'),
                        help='SQLite file to read (default: HDC_DB_PATH)')
    parser.add_argument('--target-url', default=os.environ.get('SUPABASE_DB_URL'),
                        help='Supabase Postgres URL (default: SUPABASE_DB_URL)')
    parser.add_argument('--instance-dir', default=os.environ.get('HDC_INSTANCE_DIR'),
                        help='Instance directory used for drawing/file migration')
    parser.add_argument('--photos-dir', default=os.path.join(BASE_DIR, 'static', 'hdc', 'tool-images'))
    parser.add_argument('--backups-dir', help='Existing backup ZIP directory (default: INSTANCE_DIR/backups)')
    parser.add_argument('--files', action='store_true', help='Also copy drawings, tool photos, and backup ZIPs to Supabase Storage')
    parser.add_argument('--batch-size', type=int, default=500)
    parser.add_argument('--yes', action='store_true', help='Confirm an empty-target destructive migration')
    args = parser.parse_args(argv)
    if not args.yes:
        parser.error('Refusing to run without --yes; review the target and back it up first.')
    source = args.source or os.path.join(BASE_DIR, 'hdc_instance', 'hdc_erp.db')
    if not args.target_url:
        parser.error('Set SUPABASE_DB_URL or pass --target-url.')
    normalized_target = normalize_database_url(args.target_url)
    if not normalized_target.lower().startswith(('postgresql:', 'postgresql+')):
        parser.error('The migration target must be a Postgres URL '
                     '(postgresql:// or postgres://).')
    if not os.path.isfile(source):
        parser.error(f'SQLite source does not exist: {source}')
    # Storage helpers read the same environment as the app.  No URL is printed.
    os.environ['SUPABASE_DB_URL'] = args.target_url
    copy_database(source, args.target_url, max(1, args.batch_size))
    if args.files:
        instance = args.instance_dir or os.path.join(BASE_DIR, 'hdc_instance')
        copy_files(os.path.join(instance, 'stage_drawings'), args.photos_dir,
                   args.backups_dir or os.path.join(instance, 'backups'))
    print('Next: create/link Supabase Auth users and reset their passwords; local password hashes were not copied.')


if __name__ == '__main__':
    main()
