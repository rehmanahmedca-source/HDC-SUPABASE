"""Record Money gap closures: stage, seed parties, settlement mirrors,
attachments, future-date guard, paisa backfill.

Covers the findings of RECORD_MONEY_AUDIT.md:
  * G2 party directory seeds itself from the existing masters (and on the
    first form render when empty);
  * G3 the form captures a project stage (engine-validated);
  * G4 Spent entries settle — supplier credit, subcontractor payment (capped
    at payable), staff salary payment, generic project cost — as tagged
    CF_ENTRY_ID mirrors with void/restore cascades and no second cash posting;
  * G5 a supporting document can be attached and viewed;
  * G6 the Note field is visible again; G7 future dates are refused;
  * G8 amount_minor backfills where the paisa twin is missing.
"""

import os
import secrets
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

os.environ.setdefault('HDC_ENV', 'test')
os.environ.setdefault('HDC_SECRET_KEY', 'unit-test-secret')
os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Admin@1234')

try:
    from qa_support import create_test_app
except ImportError:  # pragma: no cover
    from tests.qa_support import create_test_app

from hdc.extensions import db
from hdc.models.accounts import Account, AccountTransaction, Expense
from hdc.models.cashflow import CashFlowEntry, CashFlowParty
from hdc.models.materials import Supplier, SupplierLedger
from hdc.models.office import OfficeStaff, OfficeStaffLedger
from hdc.models.projects import Project, Stage
from hdc.models.subcontract import SubcontractAttendance, SubcontractPayment, Subcontractor
from hdc.models.workforce import LabourLedger, TimeEntry, Worker
from hdc.services.cashflow_register import (
    backfill_amount_minor,
    restore_manual_cash_flow_entry,
    save_cf_category,
    save_cf_subcategory,
    save_manual_cash_flow_entry,
    seed_cashflow_party_directory,
    void_manual_cash_flow_entry,
)
from hdc.services.transaction_entry import create_entry_from_form
from hdc.utils.dates import _pkt_today

NEW_TXN_URL = '/hdc/accounts/new-transaction'
TODAY = _pkt_today().isoformat()
TOMORROW = (_pkt_today() + timedelta(days=1)).isoformat()


class _FakeUpload:
    def __init__(self, filename, data=b'%PDF-1.4 fake', content_type='application/pdf'):
        self.filename = filename
        self._data = data
        self.content_type = content_type

    def read(self):
        return self._data


class RecordMoneyGapsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hdc-rmg-')
        self.app = create_test_app({
            'HDC_INSTANCE_DIR': self.tmp.name,
            'TESTING': True,
        })
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.client = self.app.test_client()
        self._login()

        self.cash = self._account('GAP Company Cash', 'cash', 1000000.0)
        self.project = Project(project_code='GAP-1', name='GAP Project',
                               client='GAP Client', status='Active',
                               contract_type='lump_sum', owner_lump_sum=500000)
        db.session.add(self.project)
        db.session.flush()
        self.stage = Stage(project_id=self.project.id, name='Foundation')
        db.session.add(self.stage)
        db.session.flush()

        self.fuel, _ = save_cf_category('Fuel & Transport', direction='out',
                                        party_mode='optional', project_mode='optional',
                                        party_types='')
        self.supplier_cat, _ = save_cf_category('Supplier Payment LR', direction='out',
                                                party_mode='required', project_mode='optional',
                                                party_types='supplier')
        self.staff_cat, _ = save_cf_category('Staff Salary LR', direction='out',
                                             party_mode='optional', project_mode='none',
                                             party_types='staff')
        self.sub_cat, _ = save_cf_category('Subcontractor Payment LR', direction='out',
                                           party_mode='optional', project_mode='optional',
                                           party_types='subcontractor')
        self.wage_cat, _ = save_cf_category('Labour & Wages', direction='out',
                                            party_mode='optional', project_mode='optional',
                                            party_types='worker')
        self.material_cat, _ = save_cf_category('Material & Purchase', direction='out',
                                                party_mode='required', project_mode='required',
                                                party_types='supplier')
        self.cement, _ = save_cf_subcategory(self.material_cat.id, 'Cement GAP')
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

    def _form(self, **over):
        form = {
            'direction': 'out', 'date': TODAY, 'amount': '1000',
            'account_id': str(self.cash.id), 'destination_account_id': '',
            'category_id': str(self.fuel.id), 'subcategory_id': '',
            'party_name': '', 'party_type': 'other', 'project_id': '',
            'stage_id': '', 'reference': '', 'description': '', 'note': '',
            '_idempotency_key': secrets.token_hex(8),
        }
        form.update(over)
        return form

    def _post(self, **over):
        entry, created = create_entry_from_form(self._form(**over))
        self.assertTrue(created)
        db.session.commit()
        return entry

    def _tagged(self, model, attr, entry):
        tag = f'CF_ENTRY_ID:{entry.id}'
        return [r for r in model.query.all() if tag in (getattr(r, attr) or '')]

    def _make_worker(self, code, name):
        from hdc.models.workforce import WorkerTrade
        if not WorkerTrade.query.filter_by(name='Mason').first():
            db.session.add(WorkerTrade(name='Mason', active_status=True))
            db.session.flush()
        w = Worker(worker_code=code, name=name, role_type='Mason',
                   wage_type='daily', base_daily_wage=1500, active_status=True)
        db.session.add(w)
        db.session.flush()
        now = datetime.now()
        db.session.add(TimeEntry(worker_id=w.id, project_id=self.project.id,
                                 check_in=now - timedelta(hours=8), check_out=now,
                                 hours=8, wage_calculated=10000.0, is_void=False))
        db.session.commit()
        return w

    # ── G2: party directory seeding ──────────────────────────────────────────

    def test_seed_party_directory_from_masters(self):
        self._make_worker('GAP-W1', 'GAP Worker One')
        db.session.add(Supplier(name='GAP Supplier Co', status='active'))
        db.session.add(Subcontractor(subcontractor_code='GAP-SUB1', name='GAP Builders',
                                     contract_type='lump_sum', lump_sum_amount=100000))
        db.session.add(OfficeStaff(staff_code='GAPST1', name='GAP Staffer',
                                   monthly_salary=60000, active_status=True))
        db.session.commit()
        self.assertEqual(CashFlowParty.query.count(), 0)

        counts = seed_cashflow_party_directory()
        db.session.commit()
        by_type = {p.party_type for p in CashFlowParty.query.all()}
        self.assertTrue({'worker', 'client', 'supplier', 'subcontractor', 'staff'} <= by_type)
        self.assertGreaterEqual(counts['total'], 5)

        again = seed_cashflow_party_directory()
        db.session.commit()
        self.assertEqual(again['total'], 0)   # idempotent

    def test_first_form_render_seeds_empty_directory(self):
        self._make_worker('GAP-W2', 'GAP Worker Two')
        self.assertEqual(CashFlowParty.query.count(), 0)
        response = self.client.get(NEW_TXN_URL)
        self.assertEqual(response.status_code, 200)
        names = {p.name for p in CashFlowParty.query.all()}
        self.assertIn('GAP Worker Two', names)

    # ── G3/G6/G7: stage, visible note, future dates ─────────────────────────

    def test_stage_captured_and_validated(self):
        entry = self._post(amount='5000', project_id=str(self.project.id),
                           stage_id=str(self.stage.id))
        self.assertEqual(entry.stage_id, self.stage.id)

        other_project = Project(project_code='GAP-2', name='GAP Other',
                                client='GAP C2', status='Active',
                                contract_type='lump_sum', owner_lump_sum=1000)
        db.session.add(other_project)
        db.session.flush()
        foreign_stage = Stage(project_id=other_project.id, name='Foreign')
        db.session.add(foreign_stage)
        db.session.commit()
        with self.assertRaises(ValueError) as cm:
            create_entry_from_form(self._form(
                amount='5000', project_id=str(self.project.id),
                stage_id=str(foreign_stage.id)))
        self.assertIn('does not belong', str(cm.exception))

    def test_form_renders_stage_picker_and_visible_note(self):
        html = self.client.get(NEW_TXN_URL).get_data(as_text=True)
        self.assertIn('id="txnStage"', html)
        self.assertIn(f'data-project="{self.project.id}"', html)
        self.assertIn('name="note" id="txnNote"', html)
        self.assertNotIn('type="hidden" name="note"', html)
        self.assertIn('name="attachment"', html)

    def test_future_date_refused(self):
        before = CashFlowEntry.query.count()
        with self.assertRaises(ValueError) as cm:
            create_entry_from_form(self._form(date=TOMORROW))
        self.assertIn('future', str(cm.exception).lower())
        self.assertEqual(CashFlowEntry.query.count(), before)

    def test_note_saved(self):
        entry = self._post(note='GAP note text')
        self.assertEqual(entry.note, 'GAP note text')

    # ── G4: settlement mirrors ───────────────────────────────────────────────

    def test_supplier_spend_settles_and_guards_double_post(self):
        from hdc.services.accounts import _accounts_post_supplier_credit_row
        supplier = Supplier(name='GAP Supplier Co', status='active')
        db.session.add(supplier)
        db.session.flush()
        db.session.add(SupplierLedger(supplier_id=supplier.id, entry_type='debit',
                                      amount=30000.0, reference_type='purchase'))
        db.session.commit()

        entry = self._post(category_id=str(self.supplier_cat.id), amount='12000',
                           party_name='GAP Supplier Co', party_type='supplier')
        credits = self._tagged(SupplierLedger, 'note', entry)
        self.assertEqual(len(credits), 1)
        self.assertEqual(float(credits[0].amount), 12000.0)
        self.assertEqual(credits[0].entry_type, 'credit')

        txns = AccountTransaction.query.filter_by(source_id=entry.id).all()
        self.assertEqual(len(txns), 1)   # exactly one cash movement

        ok, _msg, rows = _accounts_post_supplier_credit_row(credits[0],
                                                             supplier_name=supplier.name)
        db.session.commit()
        self.assertTrue(ok)
        self.assertEqual(rows, [])       # tagged mirror never re-posts cash

        live = [r for r in SupplierLedger.query.all() if not r.is_void]
        payable = (sum(float(r.amount or 0) for r in live if r.entry_type == 'debit')
                   - sum(float(r.amount or 0) for r in live if r.entry_type == 'credit'))
        self.assertEqual(payable, 18000.0)

        void_manual_cash_flow_entry(entry, reason='gap test')
        self.assertTrue(credits[0].is_void)
        restore_manual_cash_flow_entry(entry)
        self.assertFalse(credits[0].is_void)

    def test_subcontractor_spend_settles_capped_at_payable(self):
        sub = Subcontractor(subcontractor_code='GAP-SUB9', name='GAP Builders',
                            contract_type='lump_sum', lump_sum_amount=100000,
                            retention_percentage=0, work_done_percentage=0,
                            active_status=True)
        db.session.add(sub)
        db.session.flush()
        db.session.add(SubcontractAttendance(subcontractor_id=sub.id,
                                             date=_pkt_today(), present_count=1,
                                             work_done_pct=50.0))
        db.session.commit()
        self.assertEqual(float(sub.payable_balance), 50000.0)

        entry = self._post(category_id=str(self.sub_cat.id), amount='80000',
                           party_name='GAP Builders', party_type='subcontractor',
                           project_id=str(self.project.id))
        rows = self._tagged(SubcontractPayment, 'notes', entry)
        self.assertEqual(len(rows), 1)
        self.assertEqual(float(rows[0].amount), 50000.0)   # capped at payable
        db.session.expire_all()
        self.assertEqual(float(sub.payable_balance), 0.0)

    def test_staff_salary_settles(self):
        from hdc.services.accounts import _accounts_upsert_office_staff_ledger_txn
        from hdc.services.ledger import _office_staff_ledger_snapshot
        member = OfficeStaff(staff_code='GAPST9', name='GAP Staffer',
                             monthly_salary=60000, active_status=True)
        db.session.add(member)
        db.session.commit()

        entry = self._post(category_id=str(self.staff_cat.id), amount='20000',
                           party_name='GAP Staffer', party_type='staff')
        rows = self._tagged(OfficeStaffLedger, 'notes', entry)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].entry_type, 'payment')
        self.assertEqual(float(rows[0].amount), 20000.0)
        self.assertEqual(float(_office_staff_ledger_snapshot(member.id)['paid']), 20000.0)

        ok, _msg, txn_rows = _accounts_upsert_office_staff_ledger_txn(member, rows[0])
        db.session.commit()
        self.assertTrue(ok)
        self.assertEqual(txn_rows, [])   # guard: no second cash posting

    def test_generic_project_spend_becomes_project_cost(self):
        from hdc.services.accounts import _accounts_post_expense_row
        entry = self._post(amount='5000', project_id=str(self.project.id),
                           stage_id=str(self.stage.id))
        expenses = self._tagged(Expense, 'remarks', entry)
        self.assertEqual(len(expenses), 1)
        self.assertEqual(expenses[0].project_id, self.project.id)
        self.assertEqual(expenses[0].stage_id, self.stage.id)
        self.assertEqual(float(expenses[0].amount), 5000.0)

        ok, _msg, rows = _accounts_post_expense_row(expenses[0])
        db.session.commit()
        self.assertTrue(ok)
        self.assertEqual(rows, [])

        void_manual_cash_flow_entry(entry, reason='gap test')
        self.assertTrue(expenses[0].is_void)

    def test_wage_spend_does_not_double_book_project_cost(self):
        worker = self._make_worker('GAP-W3', 'GAP Wage Worker')
        entry = self._post(category_id=str(self.wage_cat.id), amount='4000',
                           worker_id=str(worker.id), project_id=str(self.project.id))
        self.assertEqual(len(self._tagged(LabourLedger, 'notes', entry)), 1)
        self.assertEqual(self._tagged(Expense, 'remarks', entry), [])

    def test_material_purchase_stays_cash_only(self):
        supplier = Supplier(name='GAP Material Co', status='active')
        db.session.add(supplier)
        db.session.commit()
        entry, created = save_manual_cash_flow_entry(
            direction='out', amount=1000.0, account_id=self.cash.id,
            category_id=self.material_cat.id, subcategory_ids=[str(self.cement.id)],
            material_items=[{'subcategory_id': str(self.cement.id), 'quantity': '10',
                             'unit': 'bags', 'unit_price': '100', 'specification': ''}],
            party_name='GAP Material Co', party_type='supplier',
            project_id=self.project.id,
            idempotency_key=secrets.token_hex(8))
        self.assertTrue(created)
        db.session.commit()
        self.assertEqual(self._tagged(SupplierLedger, 'note', entry), [])
        self.assertEqual(self._tagged(Expense, 'remarks', entry), [])

    # ── G5: supporting documents ─────────────────────────────────────────────

    def test_attachment_stored_and_viewable(self):
        with mock.patch('hdc.services.supabase_storage.upload', return_value={}):
            entry, created = create_entry_from_form(
                self._form(amount='7000'),
                attachment_file=_FakeUpload('bill.pdf', b'%PDF-1.4 gap'))
        self.assertTrue(created)
        db.session.commit()
        self.assertTrue((entry.attachment_uri or '').startswith('supabase://'))
        self.assertEqual(entry.attachment_name, 'bill.pdf')

        from hdc.services.cashflow_register import register_row_dicts, register_rows
        row = [r for r in register_row_dicts(register_rows()) if r['id'] == entry.id][0]
        self.assertTrue(row['has_attachment'])
        self.assertEqual(row['attachment_name'], 'bill.pdf')

        with mock.patch('hdc.services.supabase_storage.signed_url_for_uri',
                        return_value='https://example.test/doc.pdf'):
            response = self.client.get(
                f'/hdc/accounts/cashflow/register/entry/{entry.id}/attachment')
        self.assertEqual(response.status_code, 302)
        self.assertIn('example.test', response.headers.get('Location', ''))

    def test_attachment_bad_type_and_oversize_refused(self):
        before = CashFlowEntry.query.count()
        with mock.patch('hdc.services.supabase_storage.upload', return_value={}):
            with self.assertRaises(ValueError) as cm:
                create_entry_from_form(self._form(),
                                       attachment_file=_FakeUpload('evil.exe', b'MZ'))
            self.assertIn('PDF or an image', str(cm.exception))
            with self.assertRaises(ValueError) as cm:
                create_entry_from_form(
                    self._form(),
                    attachment_file=_FakeUpload('big.pdf', b'x' * (8 * 1024 * 1024 + 1)))
            self.assertIn('larger than 8 MB', str(cm.exception))
        self.assertEqual(CashFlowEntry.query.count(), before)

    # ── G8: paisa twin backfill ──────────────────────────────────────────────

    def test_backfill_amount_minor(self):
        entry = self._post(amount='1234.56')
        tx = AccountTransaction.query.get(entry.account_tx_id)
        from sqlalchemy import text
        db.session.execute(text(
            "UPDATE hdc_account_txn SET amount_minor = NULL WHERE id = :i"),
            {'i': tx.id})
        db.session.execute(text(
            "UPDATE hdc_cash_flow_entry SET amount_minor = NULL WHERE id = :i"),
            {'i': entry.id})
        db.session.commit()
        db.session.expire_all()

        done = backfill_amount_minor()
        db.session.commit()
        self.assertGreaterEqual(done.get('cash_flow_entry', 0), 1)
        self.assertGreaterEqual(done.get('account_txn', 0), 1)
        db.session.expire_all()
        self.assertEqual(int(entry.amount_minor), 123456)
        self.assertEqual(int(tx.amount_minor), 123456)


if __name__ == '__main__':
    unittest.main()
