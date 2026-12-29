"""Regression cases for destructive cross-module lifecycle paths."""
from sqlalchemy import text
from qa_support import IsolatedAppTest
from hdc.extensions import db
from hdc.models.accounts import Account, AccountTransaction, Expense, ExpenseCategory
from hdc.models.projects import Project, Stage
from hdc.models.tool_rental import Tool, ToolRental
from hdc.services.accounts import _account_balance
from hdc.services.tool_tracking import tool_ledger
from hdc.utils.dates import _pkt_today


class CrossModuleDeletionSafetyTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            p = Project(project_code='SAFE-QA', name='Safety Project')
            db.session.add(p); db.session.flush()
            stage = Stage(project_id=p.id, name='Work stage')
            db.session.add(stage); db.session.flush()
            self.pid, self.sid = p.id, stage.id
            cash = Account.query.filter_by(name='Company Cash').one()
            cash.opening_balance = 1000
            self.cash = cash.id
            self.category = ExpenseCategory.query.filter_by(active_status=True).first().id
            db.session.commit()

    def _expense(self):
        self.form('/hdc/expenses', project_id=self.pid, stage_id=self.sid,
                  category_id=self.category, amount=100, date=_pkt_today().isoformat())
        with self.app.app_context():
            exp = Expense.query.filter_by(project_id=self.pid).one()
            tx = AccountTransaction.query.filter(AccountTransaction.source_type.like('expense%'),
                                                 AccountTransaction.source_id == exp.id).one()
            return exp.id, tx.id

    def _wipe(self, target):
        return self.client.post('/hdc/settings', data={'_csrf_token': self.token, 'action': 'wipe_data',
            'wipe_targets': target, 'wipe_confirm_text': 'WIPE', 'wipe_confirm_check': '1'}, follow_redirects=True)

    def test_stage_with_expense_and_account_history_is_not_deleted(self):
        eid, tid = self._expense()
        response = self.client.post(f'/hdc/stage/{self.sid}/delete', data={'_csrf_token': self.token}, follow_redirects=True)
        self.assertIn(b'linked history', response.data)
        with self.app.app_context():
            self.assertIsNotNone(db.session.get(Stage, self.sid))
            self.assertEqual(db.session.get(Expense, eid).stage_id, self.sid)
            self.assertEqual(db.session.get(AccountTransaction, tid).stage_id, self.sid)
            self.assertEqual(db.session.execute(text(
                "SELECT COUNT(*) FROM pg_constraint WHERE contype = 'f' AND NOT convalidated"
            )).scalar(), 0)

    def test_empty_stage_can_still_be_deleted(self):
        self.form(f'/hdc/stage/{self.sid}/delete')
        with self.app.app_context(): self.assertIsNone(db.session.get(Stage, self.sid))

    def test_project_wipe_with_dependencies_is_refused_atomically(self):
        eid, tid = self._expense()
        response = self._wipe('projects')
        self.assertIn(b'Cannot wipe', response.data)
        with self.app.app_context():
            self.assertIsNotNone(db.session.get(Project, self.pid))
            self.assertEqual(db.session.get(Expense, eid).project_id, self.pid)
            self.assertEqual(db.session.get(AccountTransaction, tid).stage_id, self.sid)
            self.assertEqual(db.session.execute(text(
                "SELECT COUNT(*) FROM pg_constraint WHERE contype = 'f' AND NOT convalidated"
            )).scalar(), 0)

    def test_expense_wipe_with_account_history_is_refused_atomically(self):
        eid, tid = self._expense()
        response = self._wipe('expenses')
        self.assertIn(b'Cannot wipe', response.data)
        with self.app.app_context():
            self.assertIsNotNone(db.session.get(Expense, eid))
            self.assertFalse(db.session.get(AccountTransaction, tid).is_void)
            self.assertEqual(_account_balance(self.cash), 900)

    def test_empty_expense_wipe_is_allowed(self):
        response = self._wipe('expenses')
        self.assertIn(b'Wipe completed', response.data)

    def test_wipe_targets_cover_every_model_table(self):
        # A "Select All" wipe must reach every hdc_* table, or data survives
        # in modules the operator believes are empty (Cash Flow Register,
        # Loans, Shared Expenses …).  Pin that invariant here.
        from hdc.core.admin import _WIPE_TARGETS
        wiped = {t for v in _WIPE_TARGETS.values() for t in v['tables']}
        with self.app.app_context():
            model_tables = {t.name for t in db.metadata.tables.values()}
        self.assertEqual(model_tables - wiped, set())
        self.assertEqual(wiped - model_tables, set())

    def test_full_wipe_all_clears_every_module(self):
        # Exercise the whole wipe-all path: expense/account history AND a
        # cash-flow register entry must not block it, and afterwards only
        # the bootstrap admin + default seed vocabulary may remain.
        from sqlalchemy import text as _text
        eid, tid = self._expense()
        with self.app.app_context():
            db.session.execute(_text(
                "INSERT INTO hdc_cash_flow_party (name) VALUES ('Wipe Party')"))
            db.session.execute(_text(
                "INSERT INTO hdc_cash_flow_entry (direction, party_name) "
                "VALUES ('out', 'Wipe Party')"))
            db.session.commit()
        response = self.client.post('/hdc/settings', data={
            '_csrf_token': self.token, 'action': 'wipe_data',
            'wipe_targets': 'all', 'wipe_confirm_text': 'WIPE',
            'wipe_confirm_check': '1'}, follow_redirects=True)
        self.assertIn(b'Wipe completed', response.data)
        with self.app.app_context():
            leftovers = {}
            for tbl in db.metadata.tables.values():
                n = db.session.execute(_text(
                    f'SELECT COUNT(*) FROM "{tbl.name}"')).scalar()
                if n:
                    leftovers[tbl.name] = n
            seed_prefixes = ('hdc_worker_trade', 'hdc_expense_category',
                             'hdc_material_category', 'hdc_cash_flow_categor',
                             'hdc_cash_flow_subcategor',
                             'hdc_party_category', 'hdc_shared_party',
                             'hdc_account', 'hdc_runtime_flag', 'hdc_user')
            unexpected = {t: n for t, n in leftovers.items()
                          if not t.startswith(seed_prefixes)}
            self.assertEqual(unexpected, {})
            self.assertEqual(db.session.execute(_text(
                "SELECT COUNT(*) FROM hdc_cash_flow_entry")).scalar(), 0)
            self.assertEqual(db.session.execute(_text(
                "SELECT COUNT(*) FROM hdc_user WHERE username = 'admin'")).scalar(), 1)

    def _fresh_login_ok(self, password):
        client = self.app.test_client()
        client.get('/hdc/login')
        with client.session_transaction() as session:
            token = session.get('_csrf_token')
        client.post('/hdc/login', data={
            'username': 'admin', 'password': password, '_csrf_token': token})
        with client.session_transaction() as session:
            return '_user_id' in session

    def test_bootstrap_password_resyncs_to_env_after_auth_change(self):
        # Break-glass recovery (post-wipe lockout): when
        # HDC_BOOTSTRAP_ADMIN_PASSWORD is set it is authoritative, so a cold
        # start must restore the Auth password to the env value after it has
        # drifted (here simulated by an Auth-side password change).
        from hdc.core.bootstrap import _ensure_bootstrap_once, reset_bootstrap_for_tests
        from hdc.models.auth import HDCUser
        from hdc.services import supabase_auth
        with self.app.app_context():
            admin = HDCUser.query.filter_by(username='admin').one()
            supabase_auth.reset_user_password(admin, 'Changed-Pass-456')
        self.assertFalse(self._fresh_login_ok('Release-Test-Only-123'))
        reset_bootstrap_for_tests(self.app)
        _ensure_bootstrap_once(self.app)
        self.assertTrue(self._fresh_login_ok('Release-Test-Only-123'))
        self.assertFalse(self._fresh_login_ok('Changed-Pass-456'))

    def test_bootstrap_process_lock_is_transaction_scoped(self):
        # Session advisory locks leak behind transaction pooling (the unlock
        # can land on a different backend than the lock).  The bootstrap
        # lock must be transaction-scoped: held inside the context, free
        # again immediately after, with no explicit unlock.
        from hdc.core.bootstrap import _BOOTSTRAP_LOCK_KEY, _bootstrap_process_lock
        from sqlalchemy import text as _text
        with self.app.app_context():
            def _try_xact():
                with db.engine.begin() as conn:
                    return bool(conn.execute(_text(
                        'SELECT pg_try_advisory_xact_lock(:k)'),
                        {'k': _BOOTSTRAP_LOCK_KEY}).scalar())
            self.assertTrue(_try_xact())
            with _bootstrap_process_lock():
                self.assertFalse(_try_xact())
            self.assertTrue(_try_xact())

    def test_missing_bootstrap_admin_row_recreated_by_bootstrap(self):
        # If the bootstrap admin row itself is gone (e.g. a wipe under old
        # code), the lightweight startup path must recreate it, re-linking
        # the surviving Supabase Auth identity, instead of locking out.
        from hdc.core.bootstrap import _ensure_bootstrap_once, reset_bootstrap_for_tests
        from hdc.models.auth import HDCUser
        with self.app.app_context():
            admin = HDCUser.query.filter_by(username='admin').one()
            identity = admin.supabase_id
            admin.username = 'admin-orphaned'
            admin.supabase_id = None
            admin.auth_email = None
            db.session.commit()
        reset_bootstrap_for_tests(self.app)
        _ensure_bootstrap_once(self.app)
        with self.app.app_context():
            recreated = HDCUser.query.filter_by(username='admin').one()
            self.assertEqual(recreated.supabase_id, identity)
            self.assertEqual(recreated.role, 'admin')
        self.assertTrue(self._fresh_login_ok('Release-Test-Only-123'))

    def _settings_status(self, **kw):
        return self.client.get('/hdc/settings', **kw).status_code

    def test_session_survives_client_ip_change(self):
        # Flask-Login 'strong' protection fingerprints the client IP and
        # logged users out between clicks behind Vercel/rotating ISP IPs.
        # 'basic' protection (user agent only) must keep the session.
        self.assertEqual(self._settings_status(), 200)
        self.assertEqual(
            self._settings_status(environ_base={'REMOTE_ADDR': '203.0.113.9'}), 200)

    def test_transient_supabase_outage_does_not_log_out(self):
        # load_user re-validates against GoTrue; a network blip or 5xx/429
        # there must not destroy an otherwise valid local session.
        from unittest.mock import patch
        from hdc.services.supabase_client import SupabaseAPIError
        for status in (0, 429, 503):
            with self.subTest(status=status), patch(
                    'hdc.services.supabase_auth.validate_identity',
                    side_effect=SupabaseAPIError('provider unavailable', status=status)):
                self.assertEqual(self._settings_status(), 200)

    def test_genuinely_invalid_token_still_logs_out(self):
        # Fail-closed is preserved for real credential failures: invalid
        # access token + rejected refresh -> back to the login page.
        from unittest.mock import patch
        from hdc.services import supabase_auth
        from hdc.services.supabase_client import SupabaseAPIError
        with patch('hdc.services.supabase_auth.validate_identity',
                   side_effect=supabase_auth.SupabaseAuthError('invalid session')), \
             patch('hdc.services.supabase_auth.refresh_session',
                   side_effect=SupabaseAPIError('Invalid Refresh Token', status=401)):
            response = self.client.get('/hdc/settings')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/hdc/login', response.headers.get('Location', ''))

    def test_fresh_access_token_skips_network_validation(self):
        # While the JWT is comfortably unexpired, per-request validation is
        # skipped entirely (no GoTrue call, no rotation race, no blip logout).
        import base64
        import json as _json
        import time as _time
        from unittest.mock import patch
        def _jwt(exp):
            enc = lambda b: base64.urlsafe_b64encode(b).rstrip(b'=').decode()
            header = enc(b'{"alg":"HS256","typ":"JWT"}')
            payload = enc(_json.dumps({'exp': exp}).encode())
            return f'{header}.{payload}.signature'
        with self.client.session_transaction() as session:
            session['_supabase_access_token'] = _jwt(int(_time.time()) + 3600)
        with patch('hdc.services.supabase_auth.validate_identity',
                   side_effect=AssertionError('network validation must be skipped')):
            self.assertEqual(self._settings_status(), 200)

    def test_accounts_wipe_also_clears_cashflow_register(self):
        # The Cash Flow Register, Loans and Shared Expenses live in the
        # Accounts group (they post the same ledger), so wiping Accounts
        # alone clears them too instead of failing on their references.
        from sqlalchemy import text as _text
        with self.app.app_context():
            db.session.execute(_text(
                "INSERT INTO hdc_cash_flow_entry (direction, party_name) "
                "VALUES ('out', 'Grouped Party')"))
            db.session.commit()
        response = self._wipe('accounts')
        self.assertIn(b'Wipe completed', response.data)
        with self.app.app_context():
            self.assertEqual(db.session.execute(_text(
                "SELECT COUNT(*) FROM hdc_cash_flow_entry "
                "WHERE party_name = 'Grouped Party'")).scalar(), 0)

    def test_empty_project_and_stages_can_be_wiped(self):
        response = self._wipe('projects')
        self.assertIn(b'Wipe completed', response.data)
        with self.app.app_context():
            self.assertIsNone(db.session.get(Project, self.pid))
            self.assertEqual(db.session.execute(text(
                "SELECT COUNT(*) FROM pg_constraint WHERE contype = 'f' AND NOT convalidated"
            )).scalar(), 0)

    def test_rental_restores_when_original_stock_is_available(self):
        with self.app.app_context():
            tool = Tool(tool_code='SAFE-RESTORE', name='Restorable tool', total_quantity=2, unit='pcs', is_void=False)
            db.session.add(tool); db.session.commit(); tool_id = tool.id
        self.form('/hdc/tool-rental/create', txn_type='new_rental', renter_type='external',
                  customer_name='Restorable holder', billing_type='no_charge', rental_date=_pkt_today().isoformat(),
                  **{'tool_id[]': tool_id, 'qty[]': '2', 'rate[]': '0'})
        with self.app.app_context(): rid = ToolRental.query.filter_by(customer_name='Restorable holder').one().id
        self.form(f'/hdc/tool-rental/{rid}/void', void_reason='Cancelled')
        self.form(f'/hdc/tool-rental/{rid}/restore')
        with self.app.app_context():
            self.assertFalse(db.session.get(ToolRental, rid).is_void)
            self.assertTrue(tool_ledger()['totals']['reconciled'])

    def test_voided_account_history_is_archived_on_both_routes(self):
        for route in ('/hdc/accounts', '/hdc/accounts/manage'):
            with self.subTest(route=route), self.app.app_context():
                account = Account(name='History ' + route, type='person')
                db.session.add(account); db.session.flush()
                tx = AccountTransaction(from_account_id=self.cash, to_account_id=account.id,
                        executed_by_account_id=self.cash, amount=30, type='party_payment',
                        category='expense', is_void=True)
                db.session.add(tx); db.session.commit(); aid, tid = account.id, tx.id
                self.form(route, action='delete_account', account_id=aid)
                db.session.expire_all()
                self.assertTrue(db.session.get(Account, aid).is_void)
                self.assertEqual(db.session.get(AccountTransaction, tid).to_account_id, aid)
                self.form('/hdc/accounts', action='restore_transaction', transaction_id=tid)
                db.session.expire_all()
                self.assertTrue(db.session.get(AccountTransaction, tid).is_void)
                self.assertEqual(_account_balance(self.cash), 1000)

    def test_legacy_transaction_missing_party_cannot_be_restored(self):
        with self.app.app_context():
            tx = AccountTransaction(from_account_id=self.cash, executed_by_account_id=self.cash,
                        amount=30, type='party_payment', category='expense', is_void=True)
            db.session.add(tx); db.session.commit(); tid = tx.id
            self.form('/hdc/accounts', action='restore_transaction', transaction_id=tid)
            db.session.expire_all()
            self.assertTrue(db.session.get(AccountTransaction, tid).is_void)
            self.assertEqual(_account_balance(self.cash), 1000)

    def test_rental_restore_fails_after_stock_is_reissued(self):
        with self.app.app_context():
            tool = Tool(tool_code='SAFE-TOOL', name='Safety tool', total_quantity=5, unit='pcs', is_void=False)
            db.session.add(tool); db.session.commit(); tool_id=tool.id
        def issue(name):
            self.form('/hdc/tool-rental/create', txn_type='new_rental', renter_type='external',
                      customer_name=name, billing_type='no_charge', rental_date=_pkt_today().isoformat(),
                      **{'tool_id[]': tool_id, 'qty[]': '5', 'rate[]': '0'})
            with self.app.app_context(): return ToolRental.query.filter_by(customer_name=name).one().id
        first = issue('First holder')
        self.form(f'/hdc/tool-rental/{first}/void', void_reason='Cancelled')
        issue('Second holder')
        response = self.client.post(f'/hdc/tool-rental/{first}/restore', data={'_csrf_token': self.token}, follow_redirects=True)
        self.assertIn(b'insufficient available stock', response.data)
        with self.app.app_context():
            self.assertTrue(db.session.get(ToolRental, first).is_void)
            ledger = tool_ledger()
            row = next(r for r in ledger['tools'] if r['tool_id'] == tool_id)
            self.assertEqual((row['owned_qty'], row['out_qty']), (5, 5))
            self.assertTrue(ledger['totals']['reconciled'])
