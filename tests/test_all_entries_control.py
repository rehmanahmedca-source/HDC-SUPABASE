#!/usr/bin/env python3
"""All Entries as the one control center: void/restore cascades + safe edits.

Locked in here:

* Voiding (and restoring) from All Entries reverses EVERY linked record for
  every entry type -- worker settlements, subcontractor settlements and
  labour payments, personal/shared expenses, tool-rental payments, loan
  movements and project-receipt mirrors included.  Unknown source types now
  fail honestly instead of fake-succeeding while the source stays live.
* Editing from All Entries propagates to the linked source record (amounts
  in Workers/Suppliers/Projects/Staff follow), keeps ``amount_minor`` exact,
  and refuses structural-amount edits (Record Money amounts, purchase
  payments, shared-expense splits) with guidance instead of drift.
* Every row carries its section badge; the Section filter narrows the list.

Run with:
    HDC_BOOTSTRAP_ADMIN_PASSWORD='Admin@1234' \
        python -m unittest tests.test_all_entries_control -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

os.environ.setdefault('HDC_ENV', 'test')
os.environ.setdefault('HDC_SECRET_KEY', 'unit-test-secret')
os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Admin@1234')

from qa_support import create_test_app                                      # noqa: E402
from hdc.extensions import db                                      # noqa: E402
from hdc.models.accounts import (                                   # noqa: E402
    Account, AccountTransaction, Expense, OwnerPayment, PersonalExpense,
)
from hdc.models.cashflow import CashFlowEntry, CashFlowParty     # noqa: E402
from hdc.models.materials import PurchaseV2, Supplier, SupplierLedger  # noqa: E402
from hdc.models.office import OfficeStaff                           # noqa: E402
from hdc.models.projects import Project                             # noqa: E402
from hdc.models.shared_expenses import SharedExpense, SharedParty, SharedSettlement  # noqa: E402
from hdc.models.subcontract import SubcontractLabourPayment, SubcontractLabourWorker, SubcontractPayment, Subcontractor  # noqa: E402
from hdc.models.tool_rental import ToolRental, ToolRentalPayment    # noqa: E402
from hdc.models.workforce import LabourLedger, TimeEntry, Worker    # noqa: E402
from hdc.services.accounts import (                                 # noqa: E402
    _accounts_post_transaction, _accounts_toggle_transaction_void_state,
)
from hdc.services.cashflow_register import (                        # noqa: E402
    save_cf_category, save_manual_cash_flow_entry,
)
from hdc.utils.dates import _pkt_today                              # noqa: E402
from hdc.utils.money import sync_money_fields, to_minor             # noqa: E402

ADMIN_PASSWORD = os.environ['HDC_BOOTSTRAP_ADMIN_PASSWORD']
ENTRIES_URL = '/hdc/accounts/entries'


class AllEntriesControlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hdc-aec-')
        self.app = create_test_app({
            'HDC_INSTANCE_DIR': self.tmp.name,
            'TESTING': True,
        })
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.client = self.app.test_client()
        self._login()
        self.cash = self._account('AEC Company Cash', 'cash', 100000000.0)
        self.cash_id = int(self.cash.id)
        self.bank = self._account('AEC Bank', 'bank', 1000000.0,
                                  bank_name='AEC Bank', account_number='PK00-AEC-1')
        self.bank_id = int(self.bank.id)
        self.project = Project(project_code='AEC-1', name='AEC Project',
                               client='Ctrl Client', status='Active',
                               contract_type='lump_sum', owner_lump_sum=1000000)
        db.session.add(self.project)
        db.session.flush()
        self.project_id = int(self.project.id)
        self.fuel_category, _ = save_cf_category(
            'Fuel & Transport', direction='out', party_mode='optional',
            project_mode='optional', party_types='')
        self.receipt_category, _ = save_cf_category(
            'Owner Receipts', direction='in', party_mode='optional',
            project_mode='required', party_types='client',
            project_effect='receipt')
        db.session.commit()
        self._seq = 5000

    def tearDown(self):
        db.session.expire_all()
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
            'password': ADMIN_PASSWORD,
            '_csrf_token': token,
        })
        self.assertEqual(response.status_code, 302)

    def _token(self):
        with self.client.session_transaction() as session:
            return session.get('_csrf_token', '')

    def _account(self, name, acc_type, opening=0.0, **kw):
        from hdc.services.accounts import _create_account
        row = Account.query.filter_by(name=name).first()
        if row is None:
            row, message = _create_account(name, acc_type, opening_balance=opening, **kw)
            self.assertIsNotNone(row, message)
        row.opening_balance = float(opening)
        sync_money_fields(row, 'opening_balance', 'opening_balance_minor')
        db.session.commit()
        return row

    def _next_amount(self):
        self._seq += 1
        return float(self._seq)

    def _post_txn(self, source_type, source_id, amount=None, tx_type='party_payment',
                  party_name='', project_id=None, note='control test',
                  to_account_id=None, related_entity_type='', related_entity_id='',
                  stage_id=None, from_account_id=None):
        amount = amount if amount is not None else self._next_amount()
        payload = {
            'date': _pkt_today().isoformat(), 'type': tx_type,
            'amount': str(amount),
            'from_account_id': str(from_account_id or self.cash_id),
            'to_account_id': str(to_account_id) if to_account_id else '',
            'executed_by_account_id': str(from_account_id or self.cash_id),
            'related_entity_type': related_entity_type or '',
            'related_entity_id': str(related_entity_id) if related_entity_id else '',
            'party_name': party_name or 'AEC Party', 'note': note,
            'project_id': str(project_id) if project_id else '',
            'stage_id': str(stage_id) if stage_id else '',
        }
        result = _accounts_post_transaction(
            payload, source_type=source_type, source_id=source_id, commit=True)
        db.session.expire_all()
        if source_type:
            txn = (AccountTransaction.query
                   .filter(AccountTransaction.source_type.like(f'{source_type}%'),
                           AccountTransaction.source_id == int(source_id))
                   .order_by(AccountTransaction.id.desc()).first())
        else:
            txn = (AccountTransaction.query
                   .filter(AccountTransaction.party_name == party_name,
                           AccountTransaction.amount == float(amount))
                   .order_by(AccountTransaction.id.desc()).first())
        self.assertIsNotNone(txn, f'posting {source_type}#{source_id} failed: {result}')
        return txn.id

    def _toggle(self, txn_id, make_void=True):
        ok, msg, _cnt = _accounts_toggle_transaction_void_state(
            txn_id, make_void=make_void, reason='control test')
        db.session.expire_all()
        return ok, msg

    def _void_restore_roundtrip(self, txn_id, assert_live):
        """Void via All Entries' service, assert, restore, assert again."""
        ok, msg = self._toggle(txn_id, make_void=True)
        self.assertTrue(ok, msg)
        assert_live(True)
        ok, msg = self._toggle(txn_id, make_void=False)
        self.assertTrue(ok, msg)
        assert_live(False)

    def _edit_via_entries(self, txn_id, **overrides):
        txn = AccountTransaction.query.get(txn_id)
        payload = {
            'action': 'update_transaction', 'transaction_id': str(txn_id),
            'date': txn.date.isoformat() if txn.date else _pkt_today().isoformat(),
            'type': txn.type or '', 'amount': str(txn.amount or 0),
            'from_account_id': str(txn.from_account_id or ''),
            'to_account_id': str(txn.to_account_id or ''),
            'executed_by_account_id': str(txn.executed_by_account_id or txn.from_account_id or ''),
            'project_id': str(txn.project_id or ''),
            'stage_id': str(txn.stage_id or ''),
            'related_entity_type': txn.related_entity_type or '',
            'related_entity_id': str(txn.related_entity_id or ''),
            'party_name': txn.party_name or '',
            'note': txn.note or '', 'reference_id': txn.reference_id or '',
            '_csrf_token': self._token(),
        }
        payload.update({k: str(v) for k, v in overrides.items()})
        resp = self.client.post(ENTRIES_URL, data=payload, follow_redirects=False)
        self.assertEqual(resp.status_code, 302, resp.get_data(as_text=True)[:300])
        db.session.expire_all()
        return AccountTransaction.query.get(txn_id)

    def _worker(self, code, name, earned=20000.0):
        from hdc.models.workforce import WorkerTrade
        if not WorkerTrade.query.filter_by(name='Mason').first():
            db.session.add(WorkerTrade(name='Mason', active_status=True))
            db.session.flush()
        w = Worker(worker_code=code, name=name, role_type='Mason',
                   wage_type='daily', base_daily_wage=1500, active_status=True)
        db.session.add(w)
        db.session.flush()
        now = datetime.now()
        from datetime import timedelta
        db.session.add(TimeEntry(
            worker_id=w.id, project_id=self.project_id,
            check_in=now - timedelta(hours=8), check_out=now,
            hours=8, wage_calculated=float(earned), is_void=False))
        db.session.commit()
        return w

    # ── A. void/restore cascades for the previously missing types ────────────

    def test_labour_settlement_void_cascades(self):
        w = self._worker('AEC-W1', 'AEC Settlement Worker')
        row = LabourLedger(worker_id=w.id, project_id=self.project_id,
                           entry_type='settlement', amount=4000.0,
                           date=_pkt_today(), notes='settlement',
                           is_void=False)
        db.session.add(row)
        db.session.commit()
        row_id = int(row.id)
        txn_id = self._post_txn('labour_ledger_settlement', row_id)
        self._void_restore_roundtrip(
            txn_id, lambda v: self.assertEqual(
                bool(LabourLedger.query.get(row_id).is_void), v))
        self.assertTrue(AccountTransaction.query.get(txn_id))

    def test_subcontract_settlement_and_labour_payment_cascade(self):
        sub = Subcontractor(name='AEC Sub', contract_type='lump_sum')
        db.session.add(sub)
        db.session.flush()
        settlement = SubcontractPayment(
            subcontractor_id=sub.id, entry_type='settlement', amount=7000.0,
            date=_pkt_today(), notes='sub settlement', is_void=False)
        db.session.add(settlement)
        db.session.commit()
        settlement_id = int(settlement.id)
        txn_id = self._post_txn('subcontract_payment_settlement', settlement_id)
        self._void_restore_roundtrip(
            txn_id, lambda v: self.assertEqual(
                bool(SubcontractPayment.query.get(settlement_id).is_void), v))

        labour_worker = SubcontractLabourWorker(
            subcontractor_id=sub.id, name='AEC Sub Labour')
        db.session.add(labour_worker)
        db.session.flush()
        pay = SubcontractLabourPayment(
            subcontractor_id=sub.id, worker_id=labour_worker.id,
            amount=2500.0, date=_pkt_today(), notes='sub labour pay',
            is_void=False)
        db.session.add(pay)
        db.session.commit()
        pay_id = int(pay.id)
        txn_id = self._post_txn('subcontract_labour_payment', pay_id)
        self._void_restore_roundtrip(
            txn_id, lambda v: self.assertEqual(
                bool(SubcontractLabourPayment.query.get(pay_id).is_void), v))

    def test_personal_and_shared_expenses_cascade(self):
        personal = PersonalExpense(
            beneficiary_name='AEC Person', date=_pkt_today(),
            category='Travel', amount=1800.0, is_void=False)
        db.session.add(personal)
        db.session.commit()
        personal_id = int(personal.id)
        txn_id = self._post_txn('personal_expense', personal_id,
                                party_name='AEC Person')
        self._void_restore_roundtrip(
            txn_id, lambda v: self.assertEqual(
                bool(PersonalExpense.query.get(personal_id).is_void), v))

        heads = [SharedParty(name='AEC Head One'), SharedParty(name='AEC Head Two')]
        db.session.add_all(heads)
        db.session.flush()
        shared = SharedExpense(
            title='AEC Shared Bill', date=_pkt_today(), total_amount=9000.0,
            total_amount_minor=to_minor(9000), payer_party_id=heads[0].id,
            is_void=False)
        db.session.add(shared)
        db.session.flush()
        settlement = SharedSettlement(
            from_party_id=heads[0].id, to_party_id=heads[1].id,
            amount=4500.0, amount_minor=to_minor(4500), date=_pkt_today(),
            is_void=False)
        db.session.add(settlement)
        db.session.commit()

        shared_id, settlement2_id = int(shared.id), int(settlement.id)
        txn_id = self._post_txn('shared_expense', shared_id, amount=9000.0)
        self._void_restore_roundtrip(
            txn_id, lambda v: self.assertEqual(
                bool(SharedExpense.query.get(shared_id).is_void), v))
        txn_id = self._post_txn('shared_settlement', settlement2_id, amount=4500.0,
                                tx_type='transfer', to_account_id=self.bank_id)
        self._void_restore_roundtrip(
            txn_id, lambda v: self.assertEqual(
                bool(SharedSettlement.query.get(settlement2_id).is_void), v))

    def test_tool_rental_payment_void_recomputes_rental(self):
        from hdc.services.tool_rental import post_tool_rental_payment_to_accounts, recalc_rental_totals
        rental = ToolRental(rental_code='TR-AEC-1', renter_type='external',
                            customer_name='AEC Customer', billing_type='fixed_fee',
                            total_amount=10000.0, total_paid=0.0)
        db.session.add(rental)
        db.session.flush()
        payment = ToolRentalPayment(
            rental_id=rental.id, payment_date=_pkt_today(), amount=3000.0,
            payment_mode='cash', received_to_account_id=self.cash_id,
            is_void=False)
        db.session.add(payment)
        db.session.commit()
        recalc_rental_totals(rental.id)
        ok, msg, _rows = post_tool_rental_payment_to_accounts(payment, rental, commit=True)
        self.assertTrue(ok, msg)
        db.session.expire_all()
        txn = (AccountTransaction.query
               .filter(AccountTransaction.source_type.like('tool_rental_payment%'),
                       AccountTransaction.source_id == payment.id)
               .order_by(AccountTransaction.id.desc()).first())
        self.assertIsNotNone(txn)
        rental_id, txn_id, payment_id = int(rental.id), int(txn.id), int(payment.id)

        ok, msg = self._toggle(txn_id, make_void=True)
        self.assertTrue(ok, msg)
        self.assertTrue(ToolRentalPayment.query.get(payment_id).is_void)
        self.assertEqual(float(ToolRental.query.get(rental_id).total_paid), 0.0)

        ok, msg = self._toggle(txn_id, make_void=False)
        self.assertTrue(ok, msg)
        self.assertFalse(ToolRentalPayment.query.get(payment_id).is_void)
        self.assertEqual(float(ToolRental.query.get(rental_id).total_paid), 3000.0)

    def test_record_money_loan_void_reverses_loan_movement(self):
        from hdc.services.loans import _movement_for_entry, create_loan
        loan, entry = create_loan(
            direction='received', party_name='AEC Lender', principal=50000,
            account_id=self.cash_id)
        entry_id, txn_id = int(entry.id), int(entry.account_tx_id)
        movement = _movement_for_entry(entry)
        movement_id = int(movement.id)
        self.assertFalse(movement.is_void)

        ok, msg = self._toggle(txn_id, make_void=True)
        self.assertTrue(ok, msg)
        from hdc.models.loans import LoanMovement
        self.assertTrue(LoanMovement.query.get(movement_id).is_void)
        self.assertTrue(CashFlowEntry.query.get(entry_id).is_void)

        ok, msg = self._toggle(txn_id, make_void=False)
        self.assertTrue(ok, msg)
        self.assertFalse(LoanMovement.query.get(movement_id).is_void)

    def test_record_money_receipt_void_reverses_project_received(self):
        entry, _created = save_manual_cash_flow_entry(
            direction='in', amount=25000.0, account_id=self.cash_id,
            category_id=self.receipt_category.id, party_name='Ctrl Client',
            party_type='client', project_id=self.project_id,
            date_posted=datetime.combine(_pkt_today(), datetime.min.time()),
            description='owner receipt (test)')
        db.session.commit()
        entry_id, txn_id = int(entry.id), int(entry.account_tx_id)
        mirror = OwnerPayment.query.filter_by(source_entry_id=entry_id).first()
        self.assertIsNotNone(mirror, 'receipt must mirror an OwnerPayment')
        mirror_id = int(mirror.id)
        self.assertFalse(mirror.is_void)

        ok, msg = self._toggle(txn_id, make_void=True)
        self.assertTrue(ok, msg)
        self.assertTrue(OwnerPayment.query.get(mirror_id).is_void)

        ok, msg = self._toggle(txn_id, make_void=False)
        self.assertTrue(ok, msg)
        self.assertFalse(OwnerPayment.query.get(mirror_id).is_void)

    def test_unknown_source_type_fails_honestly_not_fake_success(self):
        txn_id = self._post_txn('mystery_legacy', 5)
        ok, msg = self._toggle(txn_id, make_void=True)
        self.assertFalse(ok)
        self.assertIn('cannot be voided', msg)
        self.assertFalse(AccountTransaction.query.get(txn_id).is_void)

        # Same through the page's POST: graceful redirect, never a 500,
        # and the transaction stays live.
        resp = self.client.post('/hdc/accounts', data={
            'action': 'void_transaction', 'transaction_id': str(txn_id),
            'void_reason': 'control test', '_csrf_token': self._token(),
        }, follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        db.session.expire_all()
        self.assertFalse(AccountTransaction.query.get(txn_id).is_void)

    def test_account_reversal_rows_void_normally(self):
        other_id = self._post_txn('account_reversal', 987654)
        db.session.expire_all()
        txn_id = other_id
        ok, msg = self._toggle(txn_id, make_void=True)
        self.assertTrue(ok, msg)
        self.assertTrue(AccountTransaction.query.get(txn_id).is_void)

    # ── B. edit propagation ──────────────────────────────────────────────────

    def test_edit_propagates_to_supplier_expense_and_owner_rows(self):
        # Supplier credit payment: amount follows into SupplierLedger.
        supplier = Supplier(name='AEC Supplier', status='active', is_void=False)
        db.session.add(supplier)
        db.session.flush()
        credit = SupplierLedger(
            supplier_id=supplier.id, entry_type='credit', amount=5000.0,
            reference_type='payment', note='pay', is_void=False)
        db.session.add(credit)
        db.session.commit()
        credit_id = int(credit.id)
        txn_id = self._post_txn('supplier_credit_payment', credit_id,
                                tx_type='party_payment', party_name='AEC Supplier')
        edited = self._edit_via_entries(txn_id, amount='6000')
        self.assertEqual(float(edited.amount), 6000.0)
        self.assertEqual(int(edited.amount_minor), 600000)
        self.assertEqual(float(SupplierLedger.query.get(credit_id).amount), 6000.0)

        # Project expense: amount follows into Expense (project cost).
        expense = Expense(project_id=self.project_id, amount=3200.0,
                          date=_pkt_today(), remarks='cement', is_void=False)
        db.session.add(expense)
        db.session.commit()
        expense_id = int(expense.id)
        from hdc.models.projects import Stage
        stage = Stage(project_id=self.project_id, name='AEC Stage')
        db.session.add(stage)
        db.session.commit()
        txn_id = self._post_txn('expense', expense_id, tx_type='expense_general',
                                project_id=self.project_id, stage_id=int(stage.id))
        self._edit_via_entries(txn_id, amount='3400')
        self.assertEqual(float(Expense.query.get(expense_id).amount), 3400.0)

        # Owner receipt: amount follows into OwnerPayment (project received).
        owner = OwnerPayment(project_id=self.project_id,
                             received_to_account_id=self.cash_id,
                             amount=8000.0, date=_pkt_today(), is_void=False)
        db.session.add(owner)
        db.session.commit()
        owner_id = int(owner.id)
        txn_id = self._post_txn('owner_payment', owner_id, tx_type='party_receipt',
                                party_name='Ctrl Client', project_id=self.project_id,
                                to_account_id=self.cash_id,
                                from_account_id=self.bank_id)
        self._edit_via_entries(txn_id, amount='8500')
        self.assertEqual(float(OwnerPayment.query.get(owner_id).amount), 8500.0)

        # Personal expense follows too.
        personal = PersonalExpense(beneficiary_name='AEC Person',
                                   date=_pkt_today(), category='Travel',
                                   amount=1200.0, is_void=False)
        db.session.add(personal)
        db.session.commit()
        personal_id2 = int(personal.id)
        txn_id = self._post_txn('personal_expense', personal_id2,
                                party_name='AEC Person')
        self._edit_via_entries(txn_id, amount='1300')
        self.assertEqual(float(PersonalExpense.query.get(personal_id2).amount), 1300.0)

    def test_edit_of_record_money_entry_amount_is_refused_note_propagates(self):
        entry, _created = save_manual_cash_flow_entry(
            direction='out', amount=1500.0, account_id=self.cash_id,
            category_id=self.fuel_category.id, party_name='AEC Petrol',
            party_type='other', note='old note',
            date_posted=datetime.combine(_pkt_today(), datetime.min.time()),
            description='fuel (test)')
        db.session.commit()
        entry_id, txn_id = int(entry.id), int(entry.account_tx_id)

        # Amount change refused with guidance; nothing moves.
        edited = self._edit_via_entries(txn_id, amount='9999')
        self.assertEqual(float(edited.amount), 1500.0)
        self.assertEqual(float(CashFlowEntry.query.get(entry_id).amount), 1500.0)

        # Note change propagates to the register entry.
        self._edit_via_entries(txn_id, note='corrected note')
        self.assertEqual(CashFlowEntry.query.get(entry_id).note, 'corrected note')

    def test_edit_of_purchase_payment_amount_is_refused(self):
        from hdc.models.materials import MaterialV2
        supplier = Supplier(name='AEC Purchaser', status='active', is_void=False)
        db.session.add(supplier)
        db.session.flush()
        material = MaterialV2.query.first()
        if material is None:
            material = MaterialV2(name='AEC Cement', unit='bag')
            db.session.add(material)
            db.session.flush()
        purchase = PurchaseV2(
            supplier_id=supplier.id, material_id=material.id,
            unit_price=100.0, quantity=10.0, total_amount=1000.0,
            payment_status='paid', date=_pkt_today(), is_void=False)
        db.session.add(purchase)
        db.session.commit()
        purchase_id = int(purchase.id)
        txn_id = self._post_txn('purchase_v2_paid', purchase_id,
                                tx_type='expense_material', amount=1000.0,
                                related_entity_type='supplier',
                                related_entity_id=int(supplier.id))
        edited = self._edit_via_entries(txn_id, amount='2000')
        self.assertEqual(float(edited.amount), 1000.0,
                         'purchase payment amount must not be editable here')

    # ── C. section badge + filter ────────────────────────────────────────────

    def test_entries_show_source_badges_and_section_filter(self):
        w = self._worker('AEC-W2', 'AEC Badge Worker')
        ledger_row = LabourLedger(worker_id=w.id, project_id=self.project_id,
                                  entry_type='payment', amount=2200.0,
                                  date=_pkt_today(), notes='badge pay',
                                  is_void=False)
        db.session.add(ledger_row)
        db.session.commit()
        labour_txn_id = self._post_txn(
            'labour_ledger_payment', int(ledger_row.id), amount=2200.0,
            party_name='AEC Badge Worker')
        manual_txn_id = self._post_txn(None, None, amount=2300.0,
                                       party_name='AEC Manualmarker')
        db.session.expire_all()

        page = self.client.get(ENTRIES_URL)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn('Worker Payment', html)
        self.assertIn('Manual Entry', html)
        self.assertIn('AEC Manualmarker', html)

        filtered = self.client.get(ENTRIES_URL + '?source=labour_ledger_payment')
        self.assertEqual(filtered.status_code, 200)
        fhtml = filtered.get_data(as_text=True)
        self.assertIn('AEC Badge Worker', fhtml)
        self.assertNotIn('AEC Manualmarker', fhtml)

    def test_entries_party_type_and_category_filters(self):
        db.session.add_all([
            CashFlowParty(name='Filter Supplier', party_type='supplier'),
            CashFlowParty(name='Filter Worker', party_type='worker'),
        ])
        db.session.commit()
        supplier_txn = AccountTransaction(
            date=_pkt_today(), amount=1111.0, amount_minor=to_minor(1111.0),
            type='party_payment', from_account_id=self.cash_id,
            executed_by_account_id=self.cash_id, category='expense',
            party_name='Filter Supplier', reference_id='SUP-MARK-1', note='supplier marker note', is_void=False)
        salary_txn = AccountTransaction(
            date=_pkt_today(), amount=1222.0, amount_minor=to_minor(1222.0),
            type='salary_payment', from_account_id=self.cash_id,
            executed_by_account_id=self.cash_id, category='salary',
            party_name='Filter Worker', related_entity_type='worker',
            related_entity_id=424242, reference_id='SAL-MARK-1', note='salary marker note', is_void=False)
        db.session.add_all([supplier_txn, salary_txn])
        db.session.commit()
        db.session.expire_all()

        page = self.client.get(ENTRIES_URL)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        # Both filters live in the compact filter bar, row markers visible.
        self.assertIn('Party Type', html)
        self.assertIn('name="category"', html)
        self.assertIn('SUP-MARK-1', html)
        self.assertIn('SAL-MARK-1', html)

        by_supplier = self.client.get(ENTRIES_URL + '?party_type=supplier')
        bhtml = by_supplier.get_data(as_text=True)
        self.assertIn('SUP-MARK-1', bhtml)
        self.assertNotIn('SAL-MARK-1', bhtml)

        by_worker = self.client.get(ENTRIES_URL + '?party_type=worker')
        whtml = by_worker.get_data(as_text=True)
        self.assertIn('SAL-MARK-1', whtml)
        self.assertNotIn('SUP-MARK-1', whtml)

        by_category = self.client.get(ENTRIES_URL + '?category=salary')
        chtml = by_category.get_data(as_text=True)
        self.assertIn('SAL-MARK-1', chtml)
        self.assertNotIn('SUP-MARK-1', chtml)


if __name__ == '__main__':
    unittest.main()
