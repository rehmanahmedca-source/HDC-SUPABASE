#!/usr/bin/env python3
"""Read-only orphan/scope audit for the Supabase Postgres database.

Usage: python scripts/audit_data_integrity.py --database-url "$SUPABASE_DB_URL"
Exit: 0 clean, 1 findings, 2 unable to complete.  This command never commits.
"""
import argparse
import json
import os
import sys

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError

# Allow running as ``python scripts/audit_data_integrity.py`` from any
# directory: the ``hdc`` package lives at the repository root.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def quote(name):
    return '"' + name.replace('"', '""') + '"'


def _rows(connection, sql, params=None):
    return connection.execute(text(sql), params or {}).mappings().all()


def audit(connection):
    """Inspect an existing SQLAlchemy connection without changing data."""
    inspector = inspect(connection)
    tables = {name for name in inspector.get_table_names(schema='public')
              if name.startswith('hdc_')}
    columns = {table: {column['name'] for column in inspector.get_columns(table, schema='public')}
               for table in tables}
    findings = []

    # Inspect declared foreign keys directly; this also catches broken rows
    # when a deployment has not enabled enforcement for an older schema.
    for table in sorted(tables):
        for foreign_key in inspector.get_foreign_keys(table, schema='public'):
            constrained = foreign_key.get('constrained_columns') or []
            referred = foreign_key.get('referred_table')
            referred_columns = foreign_key.get('referred_columns') or []
            if len(constrained) != 1 or len(referred_columns) != 1 or referred not in tables:
                continue
            column = constrained[0]
            parent_column = referred_columns[0]
            sql = (f'SELECT r.id, r.{quote(column)} AS ref_value FROM {quote(table)} r '
                   f'LEFT JOIN {quote(referred)} p ON p.{quote(parent_column)} = r.{quote(column)} '
                   f'WHERE r.{quote(column)} IS NOT NULL AND p.{quote(parent_column)} IS NULL')
            for row in _rows(connection, sql):
                findings.append({
                    'check': 'foreign_key_orphan', 'table': table,
                    'row_id': row['id'], 'parent_table': referred,
                    'foreign_key': foreign_key.get('name') or column,
                })

    def check(kind, table, sql):
        rows = _rows(connection, sql)
        if rows:
            findings.append({'check': kind, 'table': table, 'count': len(rows),
                             'sample_ids': [row['id'] for row in rows[:20]]})

    for table in sorted(tables):
        cols = columns[table]
        if {'id', 'project_id', 'stage_id'} <= cols and 'hdc_stage' in tables:
            check('stage_project_mismatch', table,
                  f'SELECT r.id FROM {quote(table)} r JOIN hdc_stage s ON s.id=r.stage_id '
                  'WHERE r.project_id IS NOT NULL AND r.project_id != s.project_id')
        if {'id', 'purchase_id', 'material_id'} <= cols and 'hdc_purchase_v2' in tables:
            check('purchase_material_mismatch', table,
                  f'SELECT r.id FROM {quote(table)} r JOIN hdc_purchase_v2 p ON p.id=r.purchase_id '
                  'WHERE r.material_id != p.material_id')

    # Known polymorphic references have no database FK.  Do not guess unknown
    # source types; each known mapping is checked explicitly.
    sources = {
        'expense': 'hdc_expense', 'owner_payment': 'hdc_owner_payment',
        'personal_expense': 'hdc_personal_expense', 'office_expense': 'hdc_office_expense',
        'purchase_v2_paid': 'hdc_purchase_v2',
        'labour_ledger_advance': 'hdc_labour_ledger',
        'labour_ledger_payment': 'hdc_labour_ledger',
        'labour_ledger_tip': 'hdc_labour_ledger',
    }
    tx = 'hdc_account_txn'
    if {'id', 'source_type', 'source_id'} <= columns.get(tx, set()):
        for source, parent in sources.items():
            if parent not in tables:
                continue
            sql = (f'SELECT t.id FROM {quote(tx)} t LEFT JOIN {quote(parent)} p ON p.id=t.source_id '
                   'WHERE t.source_type=:source AND t.source_id IS NOT NULL AND p.id IS NULL')
            ids = [row['id'] for row in _rows(connection, sql, {'source': source})]
            if ids:
                findings.append({'check': 'missing_transaction_source', 'source_type': source,
                                 'table': tx, 'count': len(ids), 'sample_ids': ids[:20]})
            if 'is_void' in columns[tx] and 'is_void' in columns[parent]:
                stale = [row['id'] for row in _rows(
                    connection,
                    f'SELECT t.id FROM {quote(tx)} t JOIN {quote(parent)} p ON p.id=t.source_id '
                    'WHERE t.source_type=:source AND COALESCE(t.is_void, FALSE)=FALSE AND p.is_void',
                    {'source': source})]
                if stale:
                    findings.append({'check': 'active_transaction_void_source', 'source_type': source,
                                     'table': tx, 'count': len(stale), 'sample_ids': stale[:20]})
    return {'tables_checked': len(tables), 'findings': findings,
            'clean': not findings, 'read_only': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database-url', default=os.environ.get('SUPABASE_DB_URL'),
                        help='Supabase Postgres URL (read-only)')
    args = parser.parse_args()
    if not args.database_url:
        parser.error('--database-url is required (or set SUPABASE_DB_URL)')
    engine = None
    try:
        from hdc.config import engine_connect_args, normalize_database_url
        _uri = normalize_database_url(args.database_url)
        engine = create_engine(_uri, pool_pre_ping=True,
                               connect_args=engine_connect_args(_uri))
        with engine.connect() as connection:
            connection = connection.execution_options(postgresql_readonly=True)
            report = audit(connection)
            if not report['tables_checked']:
                raise ValueError('No HDC tables found; check the database URL.')
        print(json.dumps(report, indent=2, default=str))
        return 0 if report['clean'] else 1
    except (OSError, SQLAlchemyError, ValueError) as exc:
        print(json.dumps({'error': str(exc), 'read_only': True}))
        return 2
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
