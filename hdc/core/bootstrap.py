"""HDC core.bootstrap — moved verbatim from hdc_erp.py.

See MODULARIZATION_PLAN.md for the module map.
"""

import os
import secrets
import threading
from contextlib import contextmanager

from flask import current_app
from sqlalchemy import func, inspect as sa_inspect, text

from hdc.core.flags import _runtime_flag_get, _runtime_flag_set
from hdc.core.schema import _ensure_timeentry_unique_indexes, _run_migrations
from hdc.extensions import db
from hdc.models.accounts import ExpenseCategory
from hdc.models.auth import HDCUser
from hdc.models.workforce import WorkerTrade
from hdc.services.account_classification import backfill_account_classification
from hdc.services.accounts import _backfill_accounts_scope_from_references, _backfill_owner_payment_receiving_accounts, _bootstrap_accounts_backfill_once, _mark_auto_generated_person_accounts
from hdc.services.cashflow_register import _ensure_cashflow_seed_data
from hdc.services.material_categories import _ensure_material_category_seed
from hdc.services import supabase_auth
from hdc.services.timekeeping import _migrate_attendance_to_time_entries, _reconcile_all_time_entries_once
from hdc.utils.format import _is_strong_password

def _generated_admin_password():
    """Strong random password used only when none is configured."""
    while True:
        candidate = 'Hdc1!' + secrets.token_urlsafe(18)
        ok, _msg = _is_strong_password(candidate)
        if ok:
            return candidate


def _bootstrap_admin_password(admin_username):
    """Return (password, generated) for the initial administrator.

    Operators normally only configure the Supabase keys. When
    ``HDC_BOOTSTRAP_ADMIN_PASSWORD`` is absent, a strong password is
    generated and printed once so the operator can sign in and change it.
    """
    configured = os.environ.get('HDC_BOOTSTRAP_ADMIN_PASSWORD', '').strip()
    if configured:
        return configured, False
    generated = _generated_admin_password()
    print('=' * 64)
    print('[HDC ERP] No HDC_BOOTSTRAP_ADMIN_PASSWORD set — generated one.')
    print(f'  First administrator username: {admin_username}')
    print(f'  Generated password: {generated}')
    print('  Save it now, sign in, then change it from the Users page')
    print('  (or set HDC_BOOTSTRAP_ADMIN_PASSWORD before first boot).')
    print('=' * 64)
    return generated, True


def _bootstrap_admin_username():
    return (os.environ.get('HDC_BOOTSTRAP_ADMIN_USERNAME') or 'admin').strip() or 'admin'


def _ensure_bootstrap_admin():
    """Guarantee the break-glass bootstrap admin can always sign in.

    - Row missing (fresh DB, or a data wipe removed it): recreate it,
      adopting the surviving Supabase Auth identity when one exists.
    - Row present but unlinked: link it to Supabase Auth.
    - Row present and linked, and ``HDC_BOOTSTRAP_ADMIN_PASSWORD`` is set in
      the environment: that value is the declared source of truth for this
      account, so re-sync the Auth password (and clear any suspension) to
      it.  This is the recovery path after a wipe — the generated-password
      fallback is random and unstored, so without an env-managed password
      nobody knows the recreated admin's password.  Re-sync failures are
      logged, never fatal: an Auth outage must not take the app down.

    Returns True when an admin row was found (created or pre-existing).
    """
    admin_username = _bootstrap_admin_username()
    bootstrap_admin = HDCUser.query.filter_by(username=admin_username).first()
    if bootstrap_admin is None:
        admin_pwd, _generated = _bootstrap_admin_password(admin_username)
        ok_pwd, pwd_msg = _is_strong_password(admin_pwd)
        if not ok_pwd:
            raise RuntimeError(f'Invalid bootstrap admin password: {pwd_msg}')
        first_admin = HDCUser(username=admin_username, role='admin')
        try:
            supabase_auth.provision_or_adopt_user(first_admin, admin_pwd)
        except Exception as exc:
            db.session.rollback()
            raise RuntimeError(f'Could not create Supabase bootstrap admin: {exc}') from exc
        db.session.add(first_admin)
        try:
            db.session.commit()
        except Exception:
            # A concurrent cold start may have created the row first.
            db.session.rollback()
            if HDCUser.query.filter_by(username=admin_username).first() is None:
                raise
            return True
        print(f"[HDC ERP] Initial admin created: {admin_username}")
        return True
    if not bootstrap_admin.supabase_id:
        # Existing authorization rows must be linked to a provider identity;
        # local password authentication is not a fallback.
        migration_pwd, _generated = _bootstrap_admin_password(admin_username)
        try:
            supabase_auth.provision_or_adopt_user(bootstrap_admin, migration_pwd)
            bootstrap_admin.auth_version = int(bootstrap_admin.auth_version or 0) + 1
            db.session.commit()
            print(f'[HDC ERP] Linked bootstrap admin to Supabase Auth: {admin_username}')
        except Exception as exc:
            db.session.rollback()
            raise RuntimeError(f'Could not link bootstrap admin to Supabase Auth: {exc}') from exc
        return True
    configured_pwd = os.environ.get('HDC_BOOTSTRAP_ADMIN_PASSWORD', '').strip()
    if configured_pwd:
        ok_pwd, pwd_msg = _is_strong_password(configured_pwd)
        if not ok_pwd:
            print(f'[HDC ERP] HDC_BOOTSTRAP_ADMIN_PASSWORD is weak ({pwd_msg}); '
                  'skipping bootstrap password sync.')
        else:
            try:
                supabase_auth.admin_update_user(
                    bootstrap_admin.supabase_id, password=configured_pwd,
                    ban_duration='0s')
            except Exception as exc:
                db.session.rollback()
                print(f'[HDC ERP] Bootstrap admin password sync skipped: {exc}')
    return True

def _bootstrap_hdc():
    _run_migrations()
    _migrate_attendance_to_time_entries()
    _reconcile_all_time_entries_once()
    _ensure_timeentry_unique_indexes()
    _ensure_bootstrap_admin()
    if not WorkerTrade.query.filter_by(active_status=True).first():
        default_trades = [
            'Mason', 'Labor', 'Carpenter', 'Steel Fixer',
            'Electrician', 'Plumber', 'Painter', 'Tile Fixer', 'Supervisor'
        ]
        for tr in default_trades:
            exists = db.session.query(WorkerTrade).filter(func.lower(WorkerTrade.name) == tr.lower()).first()
            if exists:
                exists.active_status = True
            else:
                db.session.add(WorkerTrade(name=tr, active_status=True))
        db.session.commit()
    if not ExpenseCategory.query.filter_by(active_status=True).first():
        default_categories = ['Food', 'Transport', 'Material', 'Labour', 'Vehicle', 'Misc', 'Tip']
        for cat in default_categories:
            exists = db.session.query(ExpenseCategory).filter(func.lower(ExpenseCategory.name) == cat.lower()).first()
            if exists:
                exists.active_status = True
            else:
                db.session.add(ExpenseCategory(name=cat, active_status=True))
        db.session.commit()
    # Item-type categories: seed the default vocabulary (Cement, Steel,
    # Electric Materials, Plumbing Materials …) the first time only.  An
    # operator's own list is never touched once the table has rows.
    _ensure_material_category_seed()
    _bootstrap_accounts_backfill_once()
    _backfill_owner_payment_receiving_accounts()
    _backfill_accounts_scope_from_references()
    _mark_auto_generated_person_accounts()
    # Cash Flow v2: seed the register's category / party vocabulary and
    # classify legacy accounts.  Both are idempotent and purely additive, so a
    # failure here is logged at debug level and never blocks startup.
    #
    # Note there is deliberately no boot-time backfill of
    # ``hdc_account_txn.amount_minor``: new rows get their paisa mirror from a
    # model listener, and every read falls back to the legacy float column via
    # ``_tx_minor_expr()`` when the mirror is absent.  Historical data is
    # therefore reconciled correctly without a migration pass.
    try:
        _ensure_cashflow_seed_data()
    except Exception as ex:
        current_app.logger.debug('Cash flow seed skipped: %s', ex)
    # Parties categories: seed the six shipped buckets once (they become
    # ordinary editable rows) and file any party that has no category yet
    # under the bucket that matches its type.  An explicit filing is never
    # touched, and deleting a category is not undone by a restart.
    try:
        from hdc.services.party_categories import (
            backfill_party_categories, ensure_party_category_seed,
        )
        ensure_party_category_seed()
        backfill_party_categories()
    except Exception as ex:
        current_app.logger.debug('Party categories seed skipped: %s', ex)
    # Shared Expenses: the FBM / HDC / Home heads, created once on an empty
    # module so the first visit already splits between the real heads.  It only
    # ever runs while the party list is empty, so it cannot resurrect a head
    # the operator deleted.
    try:
        from hdc.services.shared_expenses import ensure_shared_expense_seed_data
        ensure_shared_expense_seed_data()
    except Exception as ex:
        current_app.logger.debug('Shared expenses seed skipped: %s', ex)
    try:
        from hdc.models.accounts import Account
        backfill_account_classification(Account, db, commit=False)
    except Exception as ex:
        current_app.logger.debug('Account classification backfill skipped: %s', ex)


_HDC_BOOTSTRAP_DONE = False  # legacy compatibility flag; state is per app below


_HDC_BOOTSTRAP_LOCK = threading.Lock()


def _bootstrap_state(app_obj):
    return app_obj.extensions.setdefault(
        'hdc_bootstrap_state', {'done': False}
    )


# Fresh key for the transaction-scoped bootstrap lock.  The previous key was
# used with session-level locks that leaked behind the transaction pooler
# (the unlock could land on a different backend than the lock), so this key
# deliberately avoids the possibly-still-held leaked locks.
_BOOTSTRAP_LOCK_KEY = 0x4844435f424f4f55


@contextmanager
def _bootstrap_process_lock():
    """Serialize schema healing and seeds across all application workers.

    Transaction-scoped advisory lock: held for the duration of the lock
    connection's transaction and released automatically at commit or
    rollback.  Session-level ``pg_advisory_lock`` is unsafe behind
    Supabase's transaction pooler — lock and unlock can run on different
    backends, leaking the lock and making every later bootstrap wait until
    statement timeout.
    """
    if db.engine.dialect.name != 'postgresql':
        raise RuntimeError('Bootstrap requires Supabase Postgres.')
    with db.engine.begin() as connection:
        # Waiting for a peer worker's bootstrap must not die on the
        # database's statement_timeout; the platform timeout still bounds us.
        connection.execute(text("SET LOCAL statement_timeout = '0'"))
        connection.execute(text('SELECT pg_advisory_xact_lock(:lock_key)'),
                           {'lock_key': _BOOTSTRAP_LOCK_KEY})
        yield


def _ensure_bootstrap_once(app=None, force=False):
    """Bootstrap the active app/database once, independently per app.

    The old implementation used one process-global flag and one process-global
    DB path.  That was unsafe for app-factory tests and for admin tooling that
    opens more than one database in a process.
    """
    global _HDC_BOOTSTRAP_DONE
    _app_obj = (app if app is not None
                else current_app._get_current_object())
    state = _bootstrap_state(_app_obj)
    if state['done'] and not force:
        return
    with _HDC_BOOTSTRAP_LOCK:
        if state['done'] and not force:
            return
        with _app_obj.app_context():
            if not force and db.engine.dialect.name == 'postgresql':
                if sa_inspect(db.engine).has_table('hdc_user'):
                    # Lightweight additive column check for client QR portal fields
                    # (no advisory lock needed — ADD COLUMN IF NOT EXISTS is idempotent).
                    try:
                        with db.engine.begin() as conn:
                            conn.execute(text(
                                'ALTER TABLE hdc_project '
                                'ADD COLUMN IF NOT EXISTS share_token VARCHAR(48), '
                                'ADD COLUMN IF NOT EXISTS share_enabled BOOLEAN NOT NULL DEFAULT FALSE, '
                                'ADD COLUMN IF NOT EXISTS share_show_materials BOOLEAN NOT NULL DEFAULT FALSE, '
                                'ADD COLUMN IF NOT EXISTS share_show_workforce BOOLEAN NOT NULL DEFAULT FALSE'
                            ))
                            conn.execute(text(
                                'CREATE UNIQUE INDEX IF NOT EXISTS ix_hdc_project_share_token '
                                'ON hdc_project (share_token)'
                            ))
                    except Exception:
                        pass
                    # Break-glass admin guarantee on the lightweight path:
                    # a data wipe (or any other loss of the row) must never
                    # lock everyone out.  Missing row -> full bootstrap under
                    # the process lock (recreates + adopts the surviving
                    # Auth identity, re-seeds).  Present row -> link/resync
                    # only.  Failures here are logged, not fatal: the next
                    # cold start retries.
                    try:
                        if HDCUser.query.filter_by(
                                username=_bootstrap_admin_username()).first() is None:
                            with _bootstrap_process_lock():
                                _bootstrap_hdc()
                        else:
                            _ensure_bootstrap_admin()
                    except Exception as exc:
                        print(f'[HDC ERP] Bootstrap admin assurance skipped: {exc}')
                        try:
                            db.session.rollback()
                        except Exception:
                            pass
                    state['done'] = True
                    _HDC_BOOTSTRAP_DONE = True
                    return
            with _bootstrap_process_lock():
                _bootstrap_hdc()
                if not sa_inspect(db.engine).has_table('hdc_user'):
                    raise RuntimeError('Database bootstrap did not create the hdc_user table.')
        state['done'] = True
        # Keep the old exported name meaningful for legacy callers, while it
        # no longer controls whether another app is bootstrapped.
        _HDC_BOOTSTRAP_DONE = True


def reset_bootstrap_for_tests(app=None):
    """Reset bootstrap state for one app (or the active app in tests)."""
    global _HDC_BOOTSTRAP_DONE
    if app is None:
        try:
            app = current_app._get_current_object()
        except RuntimeError:
            app = None
    if app is not None:
        _bootstrap_state(app)['done'] = False
    _HDC_BOOTSTRAP_DONE = False
