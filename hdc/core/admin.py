"""HDC core.admin — moved verbatim from hdc_erp.py.

See MODULARIZATION_PLAN.md for the module map.
"""

import os
import shutil
import tempfile

from flask import current_app, g, has_request_context
from sqlalchemy import text

from hdc.config import get_runtime_settings
from hdc.core.bootstrap import _bootstrap_hdc, _ensure_bootstrap_once
from hdc.extensions import db
from hdc.models.workforce import TimeEntry
from hdc.services import supabase_storage
from hdc.services.audit import _audit_paused
from hdc.services.backups import (
    BACKUP_JSON_ARCNAME,
    BACKUP_PG_ARCNAME,
    materialize_backup,
    _import_portable_export,
    _restore_backup_files,
    _safe_extract_zip,
    _verify_extracted_backup,
)
from hdc.services.subcontract import _reconcile_subcontract_links
from hdc.services.timekeeping import _reconcile_worker_time_entries, _repair_worker_work_ledger_links
from hdc.utils.database import begin_write, incoming_foreign_key_reference

def _validate_restore_database(path):
    """Validate a PostgreSQL dump before any live database is touched."""
    if db.engine.dialect.name != 'postgresql':
        raise RuntimeError('Restore requires Supabase Postgres.')
    if not str(path).lower().endswith('.dump'):
        raise ValueError('Supabase Postgres restores require a .dump backup file.')
    from hdc.services.postgres_backup import validate_dump
    try:
        validate_dump(path, {'hdc_user', 'hdc_project', 'hdc_account', 'hdc_account_txn'})
    except Exception as exc:
        raise ValueError(f'Backup database dump is invalid or unreadable: {exc}') from exc


def _restore_from_paths(db_path):
    """Restore a validated custom-format dump into the active Supabase database."""
    _validate_restore_database(db_path)
    from hdc.services.postgres_backup import restore_dump
    db.session.remove()
    db.engine.dispose()
    restore_dump(db_path)
    _ensure_bootstrap_once(force=True)


def _restore_from_backup_zip(zip_path):
    """Verify and restore a Storage/local-scratch ZIP, then merge Storage files."""
    if supabase_storage.is_remote_uri(zip_path):
        with tempfile.TemporaryDirectory(prefix='restore-remote-') as remote_tmp:
            local_path = os.path.join(remote_tmp, os.path.basename(str(zip_path)))
            materialize_backup(zip_path, local_path)
            return _restore_from_backup_zip(local_path)
    settings = get_runtime_settings()
    os.makedirs(settings.instance_dir, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix='restore-extract-', dir=settings.instance_dir)
    try:
        _safe_extract_zip(zip_path, tmpdir)
        dump_file = os.path.join(tmpdir, BACKUP_PG_ARCNAME)
        json_file = os.path.join(tmpdir, BACKUP_JSON_ARCNAME)
        if not os.path.exists(dump_file) and not os.path.exists(json_file):
            raise ValueError('Backup ZIP must contain hdc_erp.dump or hdc_data_export.json')
        report = _verify_extracted_backup(tmpdir)
        if not report['ok']:
            raise ValueError('Backup verification failed: ' + '; '.join(report['errors']))
        if os.path.exists(dump_file):
            _restore_from_paths(dump_file)
        else:
            _import_portable_export(json_file)
            if has_request_context() and '_login_user' in g:
                from flask_login import AnonymousUserMixin
                g._login_user = AnonymousUserMixin()
            _ensure_bootstrap_once(force=True)
        try:
            return _restore_backup_files(tmpdir)
        except Exception as exc:  # pragma: no cover - defensive provider boundary
            return {'copied': 0, 'dirs': [], 'errors': [f'file restore skipped: {exc}']}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


_WIPE_TARGETS = {
    'projects': {
        'label': 'Projects, Stages, Owner Payments',
        'tables': [
            'hdc_stage_drawing',
            'hdc_stage_rate_history',
            'hdc_stage',
            'hdc_stage_definition',
            'hdc_owner_payment',
            'hdc_project',
        ],
    },
    'workforce': {
        'label': 'Workers, Attendance, Timekeeping, Payroll',
        'tables': [
            'hdc_payroll_item',
            'hdc_payroll_run',
            'hdc_attendance_mark',
            'hdc_attendance_day',
            'hdc_time_entry',
            'hdc_attendance',
            'hdc_labour_rate_history',
            'hdc_labour_ledger',
            'hdc_worker_rate',
            'hdc_worker',
        ],
    },
    'materials': {
        'label': 'Materials, Purchases, Material Usage',
        'tables': [
            # Supplier ⇄ site / category links first: they point at the
            # suppliers and categories this wipe also clears.
            'hdc_supplier_site',
            'hdc_supplier_category',
            'hdc_usage_log_v2',
            'hdc_delivery',
            'hdc_supplier_ledger',
            'hdc_purchase_v2',
            'hdc_material_v2',
            'hdc_material_classification',
            'hdc_material_subcategory',
            'hdc_material_category',
            'hdc_supplier',
            'hdc_material_usage',
            'hdc_purchase',
            'hdc_material',
        ],
    },
    'expenses': {
        'label': 'Expenses',
        'tables': [
            'hdc_expense',
        ],
    },
    'office_management': {
        'label': 'Office Management (Staff, Attendance, Office Expenses, Allowances, Categories)',
        'tables': [
            'hdc_office_staff_ledger',
            'hdc_office_staff_attendance',
            'hdc_staff_allowance',
            'hdc_allowance_category',
            'hdc_office_staff',
            'hdc_office_expense_category',
            'hdc_office_expense',
        ],
    },
    'personal_management': {
        'label': 'Personal Management (Personal Expenses + Categories)',
        'tables': [
            'hdc_personal_expense',
            'hdc_personal_expense_category',
        ],
    },
    'subcontract': {
        'label': 'Subcontractors, Events, Payments, Labour',
        'tables': [
            'hdc_subcontract_team_attendance',
            'hdc_subcontract_labour_payment',
            'hdc_subcontract_labour_worker',
            'hdc_subcontract_event',
            'hdc_subcontract_labour_attendance',
            'hdc_subcontract_attendance',
            'hdc_subcontract_payment',
            'hdc_subcontractor',
        ],
    },
    'formulas': {
        'label': 'Formulas and Estimations',
        'tables': [
            'hdc_estimation_stage',
            'hdc_estimation',
            'hdc_custom_formula',
        ],
    },
    'masters': {
        'label': 'Master Lists (Trades, Expense Categories)',
        'tables': [
            'hdc_worker_trade',
            'hdc_expense_category',
        ],
    },
    'alerts': {
        'label': 'Alerts and Activity Logs',
        'tables': [
            'hdc_alert',
            'hdc_activity_log',
            'hdc_user_activity',
        ],
    },
    'accounts': {
        'label': 'Accounts and Ledger, Cash Flow Register, Loans, Shared Expenses',
        'tables': [
            'hdc_cash_flow_entry_audit',
            'hdc_cash_flow_entry_item',
            'hdc_cash_flow_entry',
            'hdc_loan_movement',
            'hdc_loan',
            'hdc_shared_settlement',
            'hdc_shared_share',
            'hdc_shared_expense',
            'hdc_cash_day_position',
            'hdc_cash_day_lock',
            'hdc_account_reconciliation',
            'hdc_account_intent_rule',
            'hdc_account_txn',
            'hdc_account',
            'hdc_cash_flow_party',
            'hdc_cash_flow_subcategory',
            'hdc_cash_flow_category',
            'hdc_party_category',
            'hdc_shared_party',
            'hdc_runtime_flag',
        ],
    },
    'tools': {
        'label': 'Tools & Tool Rentals (Inventory, Purchases, Scrap, Rentals, Returns, Payments, Transfers, Tracking, Audit)',
        'tables': [
            'hdc_tool_serial_movement',
            'hdc_tool_serial',
            'hdc_tool_audit_line',
            'hdc_tool_audit',
            'hdc_tool_movement_log',
            'hdc_tool_rental_account_txn',
            'hdc_tool_rental_transfer_item',
            'hdc_tool_rental_return_item',
            'hdc_tool_rental_discount',
            'hdc_tool_rental_payment',
            'hdc_tool_rental_transfer',
            'hdc_tool_rental_return',
            'hdc_tool_rental_item',
            'hdc_tool_rental',
            'hdc_tool_purchase',
            'hdc_tool_scrap',
            'hdc_tool',
            'hdc_tool_category',
        ],
    },
    'users': {
        'label': 'Users',
        'tables': [
            'hdc_user',
        ],
    },
}


def _void_tool_rental_ledger_income():
    """Void ledger income that belonged to tool rentals about to be wiped.

    A tool rental payment posts an income transaction into ``hdc_account_txn``,
    and a concession posts one too (``tool_rental_discount``).  Wiping the Tools
    section must not leave either sitting in the Accounts ledger for a rental
    that no longer exists.
    """
    from hdc.services.accounts import _accounts_void_by_source_prefix
    voided = int(_accounts_void_by_source_prefix('tool_rental_payment', 'Tool data wiped'))
    voided += int(_accounts_void_by_source_prefix('tool_rental_discount', 'Tool data wiped'))
    return voided


def _drop_dead_tool_rental_account_links():
    """Drop tool-rental → account links after the Accounts tables were wiped.

    Runs *after* the deletes so the subqueries see the empty tables: the link
    rows point at transactions that are gone and the payments reference
    accounts that no longer exist.
    """
    db.session.execute(text(
        'DELETE FROM hdc_tool_rental_account_txn '
        'WHERE account_txn_id NOT IN (SELECT id FROM hdc_account_txn)'))
    db.session.execute(text(
        'UPDATE hdc_tool_rental_payment SET received_to_account_id = NULL '
        'WHERE received_to_account_id IS NOT NULL '
        'AND received_to_account_id NOT IN (SELECT id FROM hdc_account)'))
    db.session.commit()


def _wipe_selected_targets(target_keys):
    keys = [k for k in (target_keys or []) if k in _WIPE_TARGETS]
    if not keys:
        return {'targets': [], 'tables': 0}
    if db.engine.dialect.name != 'postgresql':
        raise RuntimeError('Data wipes require Supabase Postgres.')
    tables = []
    for key in keys:
        for table in _WIPE_TARGETS[key]['tables']:
            if table not in tables:
                tables.append(table)
    wipe_tools = 'tools' in keys
    wipe_accounts = 'accounts' in keys
    conn = db.session.connection()
    begin_write(conn)
    try:
        if wipe_tools and not wipe_accounts:
            _void_tool_rental_ledger_income()
            # Raw-SQL executes on the session connection below do not
            # autoflush ORM changes, so push the void flags explicitly.
            db.session.flush()
        # An Accounts-only wipe unlinks tool-rental rows instead of deleting
        # them (see _drop_dead_tool_rental_account_links), so the two
        # tool-rental references into Accounts must not block it.  Their dead
        # rows are removed below, before the dropped FKs are restored.
        dependency_exclusions = list(tables)
        if wipe_accounts and not wipe_tools:
            dependency_exclusions += ['hdc_tool_rental_account_txn', 'hdc_tool_rental_payment']
        for target in tables:
            dependency = incoming_foreign_key_reference(conn, target, excluded_tables=dependency_exclusions)
            if dependency:
                raise ValueError(f'Cannot wipe: {dependency[0]} still references {target}. '
                                 'Select the related data groups or retain the history.')
        if not wipe_accounts:
            for target, prefix in (('hdc_expense', 'expense'), ('hdc_owner_payment', 'owner_payment'),
                                   ('hdc_tool_rental_payment', 'tool_rental_payment'),
                                   ('hdc_tool_rental_discount', 'tool_rental_discount')):
                if target not in tables:
                    continue
                found = conn.execute(text(
                    f'SELECT 1 FROM hdc_account_txn AS txn JOIN "{target}" AS source '
                    'ON txn.source_id = source.id '
                    'WHERE (lower(txn.source_type) = :prefix '
                    'OR lower(txn.source_type) LIKE :pattern) '
                    'AND COALESCE(txn.is_void, FALSE) = FALSE LIMIT 1'),
                    {'prefix': prefix, 'pattern': prefix + ':%'}).first()
                if found:
                    raise ValueError(f'Cannot wipe {target}: Accounts still contains linked history. '
                                     'Retain the history or select Accounts as well.')
        from hdc.core.postgres import drop_foreign_keys, restore_foreign_keys
        dropped = drop_foreign_keys(conn, tables)
        for table in tables:
            conn.exec_driver_sql('DELETE FROM "' + table.replace('"', '""') + '"')
        if wipe_accounts and not wipe_tools:
            # Remove dead tool-rental account links now, inside the wipe
            # transaction, so restoring the FKs above validates cleanly.
            conn.execute(text(
                'DELETE FROM hdc_tool_rental_account_txn '
                'WHERE account_txn_id NOT IN (SELECT id FROM hdc_account_txn)'))
            conn.execute(text(
                'UPDATE hdc_tool_rental_payment SET received_to_account_id = NULL '
                'WHERE received_to_account_id IS NOT NULL '
                'AND received_to_account_id NOT IN (SELECT id FROM hdc_account)'))
        restore_foreign_keys(conn, dropped)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    if wipe_accounts and not wipe_tools:
        _drop_dead_tool_rental_account_links()
    # The deletes above bypassed the ORM, so already-loaded instances of the
    # wiped tables (notably the signed-in admin when Users were wiped) are
    # stale.  Detach just those before bootstrap re-seeds, or SQLAlchemy
    # raises ObjectDeletedError trying to refresh the vanished rows.  Other
    # instances (e.g. the current user on a non-user wipe) stay bound.
    for _obj in list(db.session.identity_map.values()):
        if getattr(type(_obj), '__tablename__', None) in tables:
            db.session.expunge(_obj)
    if 'users' in keys and has_request_context() and '_login_user' in g:
        # Flask-Login caches the (now deleted) signed-in user on ``g`` and the
        # permission query-scope interceptor reads its attributes during the
        # bootstrap seeds below.  Swap in an anonymous user so those reads
        # stay inert; the settings handler logs the session out right after.
        from flask_login import AnonymousUserMixin
        g._login_user = AnonymousUserMixin()
    with _audit_paused():
        _bootstrap_hdc()
    try:
        with db.engine.connect() as connection:
            connection = connection.execution_options(isolation_level='AUTOCOMMIT')
            connection.execute(text('VACUUM (ANALYZE)'))
            connection.commit()
    except Exception as ex:
        current_app.logger.warning('Post-wipe vacuum skipped: %s', ex)
    return {'targets': keys, 'tables': len(tables)}


def _run_admin_maintenance(project_id=None):
    stats = {
        'subcontract_link_updates': 0,
        'workers_processed': 0
    }
    stats['subcontract_link_updates'] = int(_reconcile_subcontract_links() or 0)
    q = db.session.query(TimeEntry.worker_id).filter(TimeEntry.worker_id.isnot(None))
    if project_id:
        q = q.filter(TimeEntry.project_id == project_id)
    worker_ids = [wid for (wid,) in q.distinct().all() if wid]
    for wid in worker_ids:
        _reconcile_worker_time_entries(wid)
        _repair_worker_work_ledger_links(wid)
    db.session.commit()
    stats['workers_processed'] = len(worker_ids)
    return stats
