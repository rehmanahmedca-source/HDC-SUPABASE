"""Worker money void/restore grace + related hardening.

Pins the behaviour verified in the worker/accounts audit:
* voiding a tip transaction from Accounts cascades to the labour ledger
  row AND the mirrored Tip expense (and restore brings all three back) --
  otherwise the tip reconciler resurrects the ledger row on the next view;
* the tip reconciler recreates BOTH the ledger row and its cash posting
  when only the expense survived;
* suspended workers cannot receive payments/advances from the worker
  screens (the Accounts flow already refused them);
* editing a worker's wage in the profile records rate history;
* the Workers list renders Paid amounts from the grouped snapshots.
"""

from datetime import datetime

try:
    from qa_support import IsolatedAppTest
except ImportError:  # pragma: no cover
    from tests.qa_support import IsolatedAppTest


class WorkerVoidSyncTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        from hdc.extensions import db
        from hdc.models.accounts import Account
        from hdc.models.projects import Project, Stage
        from hdc.models.workforce import Worker, WorkerTrade

        with self.app.app_context():
            db.session.add(Account(name='VoidSync Company Cash', type='company',
                                   opening_balance=1000000, status='active', is_void=False))
            # The posting helpers draw from the default company cash account
            # (seeded with a zero balance); fund it so tip postings are not
            # overdraft-blocked.
            from hdc.services.accounts import _accounts_default_company_cash
            _default_acc = _accounts_default_company_cash()
            if _default_acc is not None:
                _default_acc.opening_balance = 1000000.0
            if not WorkerTrade.query.filter_by(name='Mason').first():
                db.session.add(WorkerTrade(name='Mason', active_status=True))
                db.session.flush()
            project = Project(project_code='VS-1', name='VoidSync Project', status='active',
                              contract_type='lump_sum', owner_lump_sum=1000000)
            db.session.add(project)
            db.session.flush()
            stage = Stage(project_id=project.id, name='VS Stage', contract_basis='Lump Sum',
                          lump_sum_value=1000000)
            db.session.add(stage)
            db.session.flush()
            self.project_id = project.id
            self.stage_id = stage.id
            self.worker_id = self._make_worker('VS-W1', 'Void Sync Worker', active=True)
            self.suspended_id = self._make_worker('VS-W2', 'Suspended Worker', active=False)
            db.session.commit()

    def _make_worker(self, code, name, active=True):
        from hdc.extensions import db
        from hdc.models.workforce import Worker
        w = Worker(worker_code=code, name=name, role_type='Mason', wage_type='daily',
                   base_daily_wage=1500, active_status=active)
        db.session.add(w)
        db.session.flush()
        return w.id

    def _make_tip(self, worker_id, worker_name, amount=500):
        """Create Expense + ledger tip + cash txn, mirroring the payment flow."""
        from hdc.extensions import db
        from hdc.models.accounts import Expense
        from hdc.models.workforce import LabourLedger
        from hdc.services.accounts import _accounts_post_labour_ledger_row
        from hdc.services.lookups import _ensure_expense_category
        from hdc.utils.dates import _pkt_today

        today = _pkt_today()
        cat = _ensure_expense_category('Tip')
        exp = Expense(project_id=self.project_id, stage_id=self.stage_id,
                      tip_worker_id=worker_id, category_id=cat.id, amount=float(amount),
                      date=today, activity_at=datetime.combine(today, datetime.min.time()),
                      remarks='Tip', is_void=False)
        db.session.add(exp)
        db.session.flush()
        remarks = f'Tip for {worker_name} | TIP_WORKER_ID:{worker_id} | TIP_EXPENSE_ID:{exp.id}'
        exp.remarks = remarks
        row = LabourLedger(worker_id=worker_id, entry_type='tip', amount=float(amount),
                           date=today, activity_at=datetime.combine(today, datetime.min.time()),
                           project_id=self.project_id, stage_id=self.stage_id,
                           notes=remarks, is_void=False)
        db.session.add(row)
        db.session.flush()
        ok, msg, rows = _accounts_post_labour_ledger_row(row, worker_name=worker_name, commit=True)
        self.assertTrue(ok, msg)
        txn = rows[0] if rows else None
        if txn is None:
            from hdc.models.accounts import AccountTransaction
            txn = (AccountTransaction.query
                   .filter(AccountTransaction.source_id == row.id,
                           AccountTransaction.source_type.like('labour_ledger_tip%')).first())
        self.assertIsNotNone(txn)
        db.session.commit()
        return exp.id, row.id, txn.id

    def test_accounts_void_cascades_to_ledger_and_expense_and_restores(self):
        from hdc.extensions import db
        from hdc.models.accounts import AccountTransaction, Expense
        from hdc.models.workforce import LabourLedger
        from hdc.services.accounts import _accounts_toggle_transaction_void_state

        with self.app.app_context():
            exp_id, row_id, txn_id = self._make_tip(self.worker_id, 'Void Sync Worker')

            ok, msg, _n = _accounts_toggle_transaction_void_state(txn_id, make_void=True, reason='test void')
            self.assertTrue(ok, msg)
            db.session.expire_all()
            self.assertTrue(LabourLedger.query.get(row_id).is_void)
            self.assertTrue(Expense.query.get(exp_id).is_void)
            self.assertTrue(AccountTransaction.query.get(txn_id).is_void)

            ok, msg, _n = _accounts_toggle_transaction_void_state(txn_id, make_void=False)
            self.assertTrue(ok, msg)
            db.session.expire_all()
            self.assertFalse(LabourLedger.query.get(row_id).is_void)
            self.assertFalse(Expense.query.get(exp_id).is_void)
            self.assertFalse(AccountTransaction.query.get(txn_id).is_void)

    def test_tip_reconciler_recreates_ledger_and_cash(self):
        from hdc.extensions import db
        from hdc.models.accounts import AccountTransaction, Expense
        from hdc.models.workforce import LabourLedger, Worker
        from hdc.services.lookups import _ensure_expense_category
        from hdc.services.timekeeping import _reconcile_worker_tip_ledger
        from hdc.utils.dates import _pkt_today

        with self.app.app_context():
            today = _pkt_today()
            cat = _ensure_expense_category('Tip')
            exp = Expense(project_id=self.project_id, stage_id=self.stage_id,
                          tip_worker_id=self.worker_id, category_id=cat.id, amount=750.0,
                          date=today, activity_at=datetime.combine(today, datetime.min.time()),
                          remarks=f'Tip for Void Sync Worker | TIP_WORKER_ID:{self.worker_id}',
                          is_void=False)
            db.session.add(exp)
            db.session.commit()
            worker = Worker.query.get(self.worker_id)

            with self.app.test_request_context('/'):
                _reconcile_worker_tip_ledger(worker)
            db.session.commit()

            row = (LabourLedger.query
                   .filter_by(worker_id=self.worker_id, entry_type='tip', is_void=False).first())
            self.assertIsNotNone(row)
            self.assertEqual(float(row.amount), 750.0)
            txn = (AccountTransaction.query
                   .filter(AccountTransaction.source_id == row.id,
                           AccountTransaction.source_type.like('labour_ledger_tip%'),
                           AccountTransaction.is_void == False).first())
            self.assertIsNotNone(txn, 'reconciled tip must restore its cash posting')
            self.assertEqual(float(txn.amount), 750.0)

    def test_suspended_worker_payment_and_advance_blocked(self):
        from hdc.extensions import db
        from hdc.models.workforce import LabourLedger

        self.form(f'/hdc/workers/{self.suspended_id}/payment',
                  amount='1000', date='2026-12-01', notes='should not post')
        self.form(f'/hdc/workers/{self.suspended_id}/advance',
                  amount='1000', date='2026-12-01', notes='should not post')
        with self.app.app_context():
            count = LabourLedger.query.filter_by(worker_id=self.suspended_id).count()
            self.assertEqual(count, 0)

    def test_profile_edit_records_rate_history(self):
        from hdc.extensions import db
        from hdc.models.workforce import WorkerRate

        self.form(f'/hdc/workers/{self.worker_id}/edit',
                  worker_code='VS-W1', name='Void Sync Worker', role_type='Mason',
                  wage_type='daily', daily_wage='1800', hourly_rate='0', rate_per_sqft='0',
                  active_status='active')
        with self.app.app_context():
            rows = (WorkerRate.query.filter_by(worker_id=self.worker_id)
                    .order_by(WorkerRate.id.asc()).all())
            self.assertGreaterEqual(len(rows), 2, 'baseline + new rate expected')
            self.assertEqual(float(rows[0].rate), 1500.0)   # baseline snapshot
            self.assertEqual(float(rows[-1].rate), 1800.0)  # profile edit
            self.assertEqual(rows[-1].wage_type, 'daily')

    def test_workers_list_shows_paid_column(self):
        from hdc.extensions import db
        from hdc.models.workforce import LabourLedger
        from hdc.utils.dates import _pkt_today

        with self.app.app_context():
            db.session.add(LabourLedger(worker_id=self.worker_id, entry_type='payment',
                                        amount=4321.0, date=_pkt_today(), is_void=False,
                                        notes='probe payment'))
            db.session.commit()
        response = self.client.get('/hdc/workers')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('>Paid</th>', html)
        self.assertIn('4,321', html)
