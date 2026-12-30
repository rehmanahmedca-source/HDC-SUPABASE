"""Record Money → Labour & Wages: pick a worker, see the payable, transact.

Selecting Labour & Wages in the shared money form must offer a real worker
pick; choosing a worker shows what is payable to them; the payment then
posts through Record Money itself and mirrors into that worker's labour
ledger (payment / tip / advance split, exactly like the Accounts payroll
flow), in the same commit as the cash.  Void/restore of the entry moves the
mirror with it, and the worker screens refuse to edit CF-sourced rows
directly so the balance and the cash can never drift apart.
"""

import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta

os.environ.setdefault('HDC_ENV', 'test')
os.environ.setdefault('HDC_SECRET_KEY', 'unit-test-secret')
os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Admin@1234')

try:
    from qa_support import create_test_app
except ImportError:  # pragma: no cover
    from tests.qa_support import create_test_app

from hdc.extensions import db
from hdc.models.accounts import Account, AccountTransaction, Expense
from hdc.models.cashflow import CashFlowCategory, CashFlowEntry
from hdc.models.projects import Project
from hdc.models.workforce import LabourLedger, TimeEntry, Worker
from hdc.services.ledger import _worker_payable_snapshot
from hdc.utils.dates import _pkt_today

MONEY_CENTER_URL = '/hdc/accounts/money-center'
NEW_TXN_URL = '/hdc/accounts/new-transaction'


class RecordMoneyWorkerWagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hdc-rmw-')
        self.app = create_test_app({
            'HDC_INSTANCE_DIR': self.tmp.name,
            'TESTING': True,
        })
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.client = self.app.test_client()
        self._login()

        self.cash = self._account('RMW Company Cash', 'cash', 1000000.0)
        self.project = Project(project_code='RMW-1', name='RMW Project',
                               client='RMW Client', status='Active',
                               contract_type='lump_sum', owner_lump_sum=1000000)
        db.session.add(self.project)
        db.session.flush()

        from hdc.services.cashflow_register import save_cf_category
        self.labour_category, _ = save_cf_category(
            'Labour & Wages', direction='out', party_mode='optional',
            project_mode='optional', party_types='worker')
        self.fuel_category, _ = save_cf_category(
            'Fuel & Transport', direction='out', party_mode='optional',
            project_mode='optional', party_types='')
        db.session.commit()

        self.worker_id = self._make_worker('RMW-W1', 'RMW Active Worker', active=True)
        self._earn(self.worker_id, 10000.0)
        self.suspended_id = self._make_worker('RMW-W2', 'RMW Suspended Worker', active=False)
        self._earn(self.suspended_id, 7000.0)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()
        self.tmp.cleanup()

    # ── helpers ──────────────────────────────────────────────────────────────

    def _login(self):
        self.client.get('/hdc/login')
        with self.client.session_transaction() as session:
            token = session['_csrf_token']
        response = self.client.post('/hdc/login', data={
            'username': 'admin',
            'password': os.environ['HDC_BOOTSTRAP_ADMIN_PASSWORD'],
            '_csrf_token': token,
        })
        self.assertEqual(response.status_code, 302)

    def _account(self, name, acc_type, opening=0.0, **kw):
        from hdc.services.accounts import _create_account
        from hdc.utils.money import sync_money_fields
        row = Account.query.filter_by(name=name).first()
        if row is None:
            row, message = _create_account(name, acc_type, opening_balance=opening, **kw)
            self.assertIsNotNone(row, message)
        row.opening_balance = float(opening)
        sync_money_fields(row, 'opening_balance', 'opening_balance_minor')
        db.session.commit()
        return row

    def _make_worker(self, code, name, active=True):
        from hdc.models.workforce import WorkerTrade
        if not WorkerTrade.query.filter_by(name='Mason').first():
            db.session.add(WorkerTrade(name='Mason', active_status=True))
            db.session.flush()
        w = Worker(worker_code=code, name=name, role_type='Mason',
                   wage_type='daily', base_daily_wage=1500, active_status=active)
        db.session.add(w)
        db.session.flush()
        return w.id

    def _earn(self, worker_id, amount):
        now = datetime.now()
        db.session.add(TimeEntry(
            worker_id=worker_id, project_id=self.project.id,
            check_in=now - timedelta(hours=8), check_out=now,
            hours=8, wage_calculated=float(amount), is_void=False))

    def _page_tokens(self, url=MONEY_CENTER_URL):
        html = self.client.get(url).get_data(as_text=True)
        csrf = re.search(r'name="_csrf_token" value="([^"]+)"', html)
        key = re.search(r'name="_idempotency_key" value="([^"]+)"', html)
        self.assertIsNotNone(csrf)
        self.assertIsNotNone(key)
        return csrf.group(1), key.group(1)

    def _submit(self, data, url=MONEY_CENTER_URL, follow=False, keep_key=None):
        csrf, key = self._page_tokens(url)
        payload = dict(data)
        payload.setdefault('action', 'create_entry')
        payload.setdefault('direction', 'out')
        payload.setdefault('date', _pkt_today().isoformat())
        payload.setdefault('account_id', str(self.cash.id))
        payload.setdefault('category_id', str(self.labour_category.id))
        payload['_csrf_token'] = csrf
        payload['_idempotency_key'] = key if keep_key is None else keep_key
        return self.client.post(url, data=payload, follow_redirects=follow)

    def _error_text(self, response):
        html = response.get_data(as_text=True)
        match = re.search(r'<div class="hdc-txn-alert-msg">(.*?)</div>', html, re.S)
        return (match.group(1).strip() if match else '')

    def _rows(self, worker_id=None):
        q = LabourLedger.query
        if worker_id:
            q = q.filter(LabourLedger.worker_id == worker_id)
        return q.order_by(LabourLedger.id.asc()).all()

    def _entry(self):
        return CashFlowEntry.query.order_by(CashFlowEntry.id.desc()).first()

    # ── the page ─────────────────────────────────────────────────────────────

    def test_page_offers_worker_picker_with_payables(self):
        html = self.client.get(MONEY_CENTER_URL).get_data(as_text=True)
        for needle in ('id="txnWorker"', 'id="txnWorkerPanel"', 'id="txnWorkerTip"',
                       'id="txnWorkerAdvance"', 'data-worker-wage="true"',
                       'data-worker-wage="false"', 'RMW Active Worker',
                       'data-payable="10000.0"', 'data-active="true"'):
            self.assertIn(needle, html, needle)
        # Payment pickers list ACTIVE workers only: the suspended worker
        # (and their payable) must not be offered at all.
        self.assertNotIn('RMW Suspended Worker', html)
        self.assertNotIn('data-payable="7000.0"', html)

    def test_page_offers_only_active_projects(self):
        finished = Project(project_code='RMW-DONE', name='RMW Finished Project',
                           client='RMW Client', status='Completed',
                           contract_type='lump_sum', owner_lump_sum=1000)
        db.session.add(finished)
        db.session.commit()
        html = self.client.get(MONEY_CENTER_URL).get_data(as_text=True)
        self.assertIn('RMW Project', html)
        self.assertNotIn('RMW Finished Project', html)

    # ── posting ──────────────────────────────────────────────────────────────

    def test_payment_within_payable_posts_and_mirrors(self):
        response = self._submit({
            'amount': '4,000', 'worker_id': str(self.worker_id)})
        self.assertEqual(response.status_code, 302)
        entry = self._entry()
        self.assertIsNotNone(entry)
        self.assertEqual(entry.direction, 'out')
        self.assertEqual(entry.party_name, 'RMW Active Worker')
        self.assertEqual(entry.party_type, 'worker')
        self.assertEqual(int(entry.category_id), int(self.labour_category.id))

        rows = self._rows(self.worker_id)
        self.assertEqual([(r.entry_type, float(r.amount), bool(r.is_void)) for r in rows],
                         [('payment', 4000.0, False)])
        self.assertIn(f'CF_ENTRY_ID:{entry.id}', rows[0].notes or '')
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['payable'], 6000.0)

        # One cash movement only: the entry's own transaction.  No separate
        # labour-ledger transaction may double-count the money.
        self.assertIsNotNone(entry.account_tx_id)
        labour_txns = AccountTransaction.query.filter(
            AccountTransaction.source_type.like('labour_ledger_%')).all()
        self.assertEqual(labour_txns, [])

    def test_overpayment_defaults_to_advance(self):
        response = self._submit({
            'amount': '12,000', 'worker_id': str(self.worker_id)})
        self.assertEqual(response.status_code, 302)
        rows = self._rows(self.worker_id)
        self.assertEqual([(r.entry_type, float(r.amount)) for r in rows],
                         [('payment', 10000.0), ('advance', 2000.0)])
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['payable'], 0.0)
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['advanced'], 2000.0)

    def test_overpayment_split_tip_and_advance(self):
        response = self._submit({
            'amount': '12,000', 'worker_id': str(self.worker_id),
            'worker_tip': '500', 'worker_advance': '1,500',
            'project_id': str(self.project.id)})
        self.assertEqual(response.status_code, 302)
        entry = self._entry()
        rows = self._rows(self.worker_id)
        self.assertEqual([(r.entry_type, float(r.amount)) for r in rows],
                         [('payment', 10000.0), ('tip', 500.0), ('advance', 1500.0)])
        # Tips never reduce what is owed — but the worker is now fully paid.
        snap = _worker_payable_snapshot(self.worker_id)
        self.assertEqual(snap['payable'], 0.0)
        self.assertEqual(snap['tip_paid'], 500.0)

        tip_expenses = Expense.query.filter(Expense.tip_worker_id == self.worker_id).all()
        self.assertEqual(len(tip_expenses), 1)
        self.assertEqual(float(tip_expenses[0].amount), 500.0)
        self.assertIn(f'TIP_EXPENSE_ID:{tip_expenses[0].id}', tip_expenses[0].remarks or '')
        self.assertIn(f'CF_ENTRY_ID:{entry.id}', tip_expenses[0].remarks or '')
        # The single entry transaction carries the whole 12,000.
        tx = db.session.get(AccountTransaction, entry.account_tx_id)
        self.assertEqual(float(tx.amount), 12000.0)

    def test_tip_needs_a_project(self):
        response = self._submit({
            'amount': '12,000', 'worker_id': str(self.worker_id),
            'worker_tip': '500', 'worker_advance': '1,500'}, follow=True)
        self.assertIn('tip needs a project', self._error_text(response))
        self.assertEqual(CashFlowEntry.query.count(), 0)
        self.assertEqual(self._rows(self.worker_id), [])

    def test_split_must_cover_excess(self):
        response = self._submit({
            'amount': '12,000', 'worker_id': str(self.worker_id),
            'worker_tip': '500', 'worker_advance': '1,000'}, follow=True)
        self.assertIn('must at least cover the excess', self._error_text(response))
        self.assertEqual(CashFlowEntry.query.count(), 0)
        self.assertEqual(self._rows(self.worker_id), [])
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['payable'], 10000.0)

    def test_split_within_payable_is_honoured(self):
        # Tip and Advance are part of the amount: even when the payment
        # stays within the payable, declared tip/advance come out of the
        # amount and only the rest settles the payable.
        response = self._submit({
            'amount': '4,000', 'worker_id': str(self.worker_id),
            'worker_tip': '500', 'worker_advance': '500',
            'project_id': str(self.project.id)})
        self.assertEqual(response.status_code, 302)
        entry = self._entry()
        rows = self._rows(self.worker_id)
        self.assertEqual([(r.entry_type, float(r.amount)) for r in rows],
                         [('payment', 3000.0), ('tip', 500.0), ('advance', 500.0)])
        snap = _worker_payable_snapshot(self.worker_id)
        self.assertEqual(snap['payable'], 6500.0)
        self.assertEqual(snap['advanced'], 500.0)
        self.assertEqual(snap['tip_paid'], 500.0)
        tip_expenses = Expense.query.filter(Expense.tip_worker_id == self.worker_id).all()
        self.assertEqual(len(tip_expenses), 1)
        self.assertEqual(float(tip_expenses[0].amount), 500.0)
        # Still one cash movement carrying the whole amount.
        tx = db.session.get(AccountTransaction, entry.account_tx_id)
        self.assertEqual(float(tx.amount), 4000.0)

    def test_tip_within_payable_needs_a_project(self):
        response = self._submit({
            'amount': '4,000', 'worker_id': str(self.worker_id),
            'worker_tip': '500'}, follow=True)
        self.assertIn('tip needs a project', self._error_text(response))
        self.assertEqual(CashFlowEntry.query.count(), 0)
        self.assertEqual(self._rows(self.worker_id), [])

    def test_split_cannot_exceed_amount(self):
        response = self._submit({
            'amount': '4,000', 'worker_id': str(self.worker_id),
            'worker_tip': '3,000', 'worker_advance': '2,000',
            'project_id': str(self.project.id)}, follow=True)
        self.assertIn('cannot exceed amount', self._error_text(response))
        self.assertEqual(CashFlowEntry.query.count(), 0)
        self.assertEqual(self._rows(self.worker_id), [])

    def test_overpayment_split_may_exceed_excess(self):
        # Declaring more than the excess as tip/advance simply settles
        # less of the payable: payment = amount - tip - advance.
        response = self._submit({
            'amount': '12,000', 'worker_id': str(self.worker_id),
            'worker_tip': '2,500', 'worker_advance': '1,000',
            'project_id': str(self.project.id)})
        self.assertEqual(response.status_code, 302)
        rows = self._rows(self.worker_id)
        self.assertEqual([(r.entry_type, float(r.amount)) for r in rows],
                         [('payment', 8500.0), ('tip', 2500.0), ('advance', 1000.0)])
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['payable'], 500.0)

    def test_suspended_worker_is_refused(self):
        response = self._submit({
            'amount': '1,000', 'worker_id': str(self.suspended_id)}, follow=True)
        self.assertIn('suspended', self._error_text(response))
        self.assertEqual(CashFlowEntry.query.count(), 0)
        self.assertEqual(self._rows(self.suspended_id), [])

    def test_missing_worker_is_refused(self):
        response = self._submit({'amount': '1,000'}, follow=True)
        self.assertIn('needs a worker', self._error_text(response))
        self.assertEqual(CashFlowEntry.query.count(), 0)

    def test_unknown_worker_is_refused(self):
        response = self._submit({
            'amount': '1,000', 'worker_id': '999999'}, follow=True)
        self.assertIn('no longer exists', self._error_text(response))
        self.assertEqual(CashFlowEntry.query.count(), 0)

    def test_double_submit_posts_once(self):
        key = 'rmw-double-submit-1'
        first = self._submit({'amount': '3,000', 'worker_id': str(self.worker_id)},
                               keep_key=key)
        self.assertEqual(first.status_code, 302)
        second = self._submit({'amount': '3,000', 'worker_id': str(self.worker_id)},
                                keep_key=key, follow=True)
        self.assertIn('duplicate was not saved', second.get_data(as_text=True))
        self.assertEqual(CashFlowEntry.query.count(), 1)
        rows = self._rows(self.worker_id)
        self.assertEqual([(r.entry_type, float(r.amount)) for r in rows],
                         [('payment', 3000.0)])
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['payable'], 7000.0)

    def test_shared_new_transaction_page_also_posts_wages(self):
        response = self._submit({
            'amount': '2,500', 'worker_id': str(self.worker_id)}, url=NEW_TXN_URL)
        self.assertEqual(response.status_code, 302)
        rows = self._rows(self.worker_id)
        self.assertEqual([(r.entry_type, float(r.amount)) for r in rows],
                         [('payment', 2500.0)])

    def test_non_worker_category_is_unchanged(self):
        response = self._submit({
            'amount': '500', 'category_id': str(self.fuel_category.id),
            'party_name': 'RMW Petrol Pump', 'party_type': 'other'})
        self.assertEqual(response.status_code, 302)
        entry = self._entry()
        self.assertIsNotNone(entry)
        self.assertEqual(int(entry.category_id), int(self.fuel_category.id))
        self.assertEqual(self._rows(), [])

    # ── void / restore / amend ───────────────────────────────────────────────

    def _post_split(self):
        response = self._submit({
            'amount': '12,000', 'worker_id': str(self.worker_id),
            'worker_tip': '500', 'worker_advance': '1,500',
            'project_id': str(self.project.id)})
        self.assertEqual(response.status_code, 302)
        return self._entry()

    def test_void_and_restore_move_the_mirror(self):
        from hdc.services.cashflow_register import (
            restore_manual_cash_flow_entry, void_manual_cash_flow_entry)
        entry = self._post_split()
        void_manual_cash_flow_entry(entry, reason='test void')
        rows = self._rows(self.worker_id)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r.is_void for r in rows))
        tip_exp = Expense.query.filter(Expense.tip_worker_id == self.worker_id).first()
        self.assertTrue(tip_exp.is_void)
        tx = db.session.get(AccountTransaction, entry.account_tx_id)
        self.assertTrue(tx.is_void)
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['payable'], 10000.0)

        restore_manual_cash_flow_entry(entry)
        self.assertTrue(all(not r.is_void for r in self._rows(self.worker_id)))
        self.assertFalse(Expense.query.get(tip_exp.id).is_void)
        self.assertFalse(db.session.get(AccountTransaction, entry.account_tx_id).is_void)
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['payable'], 0.0)

    def test_amend_carry_mirror_but_amount_change_refused(self):
        from hdc.services.cashflow_register import amend_manual_cash_flow_entry
        entry = self._post_split()
        with self.assertRaises(ValueError) as caught:
            amend_manual_cash_flow_entry(entry, amount=9999)
        self.assertIn('void it and record a new transaction', str(caught.exception))
        db.session.rollback()

        new_entry, old_entry = amend_manual_cash_flow_entry(
            entry, description='Corrected note')
        self.assertTrue(old_entry.is_void)
        self.assertFalse(new_entry.is_void)
        live = [r for r in self._rows(self.worker_id) if not r.is_void]
        self.assertEqual([(r.entry_type, float(r.amount)) for r in live],
                         [('payment', 10000.0), ('tip', 500.0), ('advance', 1500.0)])
        self.assertTrue(all(f'CF_ENTRY_ID:{new_entry.id}' in (r.notes or '') for r in live))
        self.assertEqual(_worker_payable_snapshot(self.worker_id)['payable'], 0.0)

    # ── guards on the worker screens ─────────────────────────────────────────

    def test_worker_screen_cannot_void_cf_row_directly(self):
        entry = self._post_split()
        row = [r for r in self._rows(self.worker_id) if r.entry_type == 'payment'][0]
        csrf, _key = self._page_tokens()
        response = self.client.post(
            f'/hdc/workers/{self.worker_id}/ledger/{row.id}/void',
            data={'void_reason': 'test', '_csrf_token': csrf})
        self.assertEqual(response.status_code, 302)
        db.session.expire_all()
        self.assertFalse(LabourLedger.query.get(row.id).is_void)
        self.assertFalse(CashFlowEntry.query.get(entry.id).is_void)

    def test_cash_upsert_never_double_posts_cf_rows(self):
        from hdc.services.accounts import _accounts_upsert_labour_ledger_txn
        self._post_split()
        before = AccountTransaction.query.count()
        worker = db.session.get(Worker, self.worker_id)
        for row in self._rows(self.worker_id):
            ok, _msg, _rows = _accounts_upsert_labour_ledger_txn(worker, row, commit=False)
            self.assertTrue(ok)
        db.session.rollback()
        self.assertEqual(AccountTransaction.query.count(), before)


if __name__ == '__main__':
    unittest.main()
