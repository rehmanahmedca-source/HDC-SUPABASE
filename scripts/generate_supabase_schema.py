#!/usr/bin/env python3
"""Generate Supabase-ready SQL from the application's ORM metadata.

Run from the repository root:
    python scripts/generate_supabase_schema.py

The generated file is a deployment artifact, not a runtime migration runner.
Review it in the Supabase SQL editor before applying it to an existing database.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import AddConstraint, CreateIndex, CreateTable
from sqlalchemy import ForeignKeyConstraint

# Importing the package registers every domain model on the shared metadata.
import hdc.models  # noqa: F401
from hdc.core.postgres import POSTGRES_BACKFILL_STATEMENTS, POSTGRES_INDEX_STATEMENTS
from hdc.extensions import db

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'supabase'


def ddl(statement):
    return str(statement.compile(dialect=postgresql.dialect())).strip()


def sql_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def _tables():
    """Return metadata tables in a stable order across import orders."""
    return sorted(db.metadata.tables.values(), key=lambda table: table.name)


def _foreign_keys(table):
    """Return FK constraints in a stable order, including unnamed ones."""
    return sorted(
        (constraint for constraint in table.constraints
         if isinstance(constraint, ForeignKeyConstraint)),
        key=lambda constraint: (
            tuple(constraint.columns.keys()),
            constraint.referred_table.name,
            constraint.name or '',
        ),
    )


def name_foreign_keys():
    """Give unnamed FKs stable names so the SQL can be idempotent."""
    # Reserve every explicit name first.  Otherwise an unnamed constraint early
    # in metadata order could claim a name that a later explicit constraint
    # already owns, producing duplicate Postgres constraint names.
    used = {
        constraint.name
        for table in _tables()
        for constraint in _foreign_keys(table)
        if constraint.name
    }
    for table in _tables():
        for constraint in _foreign_keys(table):
            if constraint.name:
                continue
            columns = '_'.join(constraint.columns.keys()) or 'ref'
            base = f'fk_{table.name}_{columns}_{constraint.referred_table.name}'[:55]
            candidate = base
            suffix = 2
            while candidate in used:
                candidate = f'{base}_{suffix}'[:63]
                suffix += 1
            constraint.name = candidate
            used.add(candidate)


def main():
    OUT.mkdir(exist_ok=True)
    name_foreign_keys()
    lines = [
        '-- HDC ERP Supabase schema — generated from hdc/models.',
        '-- Review and run in the Supabase SQL editor. No credentials are stored here.',
        '-- Safe for a new database; existing databases should be backed up first.',
        '',
        'BEGIN;',
        '',
    ]
    for table in _tables():
        lines.append(f'-- {table.name}')
        # Foreign keys are added after every table exists.  This is required
        # for the project/stage/estimation/subcontractor cycles.
        lines.append(ddl(CreateTable(
            table, if_not_exists=True, include_foreign_key_constraints=set())) + ';')
        lines.append('')
    lines.append('-- ORM indexes (including expression and partial indexes).')
    lines.append('-- IF NOT EXISTS keeps regenerated deployments idempotent.')
    for table in _tables():
        for index in sorted(table.indexes, key=lambda item: item.name or ''):
            if not index.name:
                continue
            lines.append(ddl(CreateIndex(index, if_not_exists=True)) + ';')
    lines.append('')
    lines.append('-- Foreign keys, added after table creation to support cyclic references.')
    lines.append('-- Each named constraint is guarded so this script can be re-run.')
    for table in _tables():
        for constraint in _foreign_keys(table):
            alter = ddl(AddConstraint(constraint))
            lines.extend([
                'DO $hdc$',
                'BEGIN',
                '  IF NOT EXISTS (',
                '    SELECT 1 FROM pg_constraint',
                f"    WHERE conrelid = {sql_literal('public.' + table.name)}::regclass",
                f"      AND conname = {sql_literal(constraint.name)}",
                '  ) THEN',
                f'    {alter};',
                '  END IF;',
                'END;',
                '$hdc$;',
                '',
            ])
    lines.append('')
    # Defense in depth: the app connects directly as the table owner, which
    # bypasses RLS, but enabling it (with no policies) denies the anon and
    # authenticated Data-API roles any access to HDC tables by default.
    lines.append('-- Row Level Security: deny direct Data-API access (app uses owner connection).')
    for table in _tables():
        lines.append(f'ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY;')
    lines.append('')
    lines.append('-- Additional PostgreSQL indexes for upgraded HDC databases.')
    for statement in POSTGRES_INDEX_STATEMENTS:
        lines.append(' '.join(statement.split()) + ';')
        lines.append('')
    lines.append('COMMIT;')
    lines.append('')
    (OUT / 'schema.sql').write_text('\n'.join(lines), encoding='utf-8')

    migration = [
        '-- Optional additive backfills for an existing Supabase Postgres database.',
        '-- Run after schema.sql. Each statement is idempotent; review before applying.',
        'BEGIN;',
        '',
    ]
    migration.extend(' '.join(statement.split()) + ';' for statement in POSTGRES_BACKFILL_STATEMENTS)
    migration.extend(['', 'COMMIT;', ''])
    (OUT / 'migrations').mkdir(exist_ok=True)
    (OUT / 'migrations' / '001_postgres_backfills.sql').write_text(
        '\n'.join(migration), encoding='utf-8')

    storage = [
        '-- Private Supabase Storage buckets used by HDC.',
        '-- The application creates missing buckets automatically; this file is',
        '-- useful when provisioning them in advance from the SQL editor.',
        '',
    ]
    for bucket in ('hdc-stage-drawings', 'hdc-tool-photos', 'hdc-backups'):
        storage.append(
            "INSERT INTO storage.buckets (id, name, public) VALUES "
            f"('{bucket}', '{bucket}', false) ON CONFLICT (id) DO NOTHING;")
    storage.append('')
    (OUT / 'storage.sql').write_text('\n'.join(storage), encoding='utf-8')
    print(f'Wrote {OUT / "schema.sql"} ({len(db.metadata.tables)} tables)')
    print(f'Wrote {OUT / "migrations" / "001_postgres_backfills.sql"}')
    print(f'Wrote {OUT / "storage.sql"}')


if __name__ == '__main__':
    main()
