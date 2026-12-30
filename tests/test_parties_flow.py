#!/usr/bin/env python3
"""Parties <-> Accounts flow: one directory, every person, both directions.

How it is supposed to work (and what these tests lock in):

* Masters -> Parties: workers, project clients, **suppliers,
  subcontractors and office staff** all file themselves into the Parties
  directory (``sync_all_master_parties``) -- on the Parties page load and
  whenever the Accounts party picker renders -- so a person created in
  Materials / Subcontractors / Office is immediately pickable in Accounts.
* Parties -> Masters: a party created in the Parties section as a supplier,
  subcontractor or office-staff member also gets the matching operational
  master record (``ensure_master_for_party``), so they can be purchased
  from / paid / salaried right away, and a Record Money payment to them
  settles their ledger.
* Money: payments posted with the party name show on the party's statement
  and in the directory totals -- the same ``hdc_account_txn`` rows Accounts
  shows.

Run with:
    HDC_BOOTSTRAP_ADMIN_PASSWORD='Admin@1234' \
        python -m unittest tests.test_parties_flow -v
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

os.environ.setdefault('HDC_ENV', 'test')
os.environ.setdefault('HDC_SECRET_KEY', 'unit-test-secret')
os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Admin@1234')

from qa_support import create_test_app                                      # noqa: E402
from hdc.extensions import db                                      # noqa: E402
from hdc.models.accounts import Account                              # noqa: E402
from hdc.models.cashflow import CashFlowParty                        # noqa: E402
from hdc.models.materials import Supplier, SupplierLedger            # noqa: E402
from hdc.models.office import OfficeStaff                            # noqa: E402
from hdc.models.subcontract import Subcontractor                     # noqa: E402
from hdc.services.cashflow_register import save_cf_category          # noqa: E402
from hdc.services.parties import sync_all_master_parties             # noqa: E402
from hdc.utils.dates import _pkt_today                               # noqa: E402
from hdc.utils.money import sync_money_fields                        # noqa: E402

ADMIN_PASSWORD = os.environ['HDC_BOOTSTRAP_ADMIN_PASSWORD']
PARTIES_URL = '/hdc/parties'
MONEY_CENTER_URL = '/hdc/accounts/money-center'


class PartiesFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hdc-pf-')
        self.app = create_test_app({
            'HDC_INSTANCE_DIR': self.tmp.name,
            'TESTING': True,
        })
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.client = self.app.test_client()
        self._login()
        self.cash = self._account('PF Company Cash', 'cash', 10000000.0)
        self.cash_id = int(self.cash.id)
        self.fuel_category, _ = save_cf_category(
            'Fuel & Transport', direction='out', party_mode='optional',
            project_mode='optional', party_types='')
        db.session.commit()
        self.fuel_category_id = int(self.fuel_category.id)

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
            'password': ADMIN_PASSWORD,
            '_csrf_token': token,
        })
        self.assertEqual(response.status_code, 302)

    def _token(self):
        with self.client.session_transaction() as session:
            return session.get('_csrf_token', '')

    def _account(self, name, acc_type, opening=0.0):
        from hdc.services.accounts import _create_account
        row = Account.query.filter_by(name=name).first()
        if row is None:
            row, message = _create_account(name, acc_type, opening_balance=opening)
            self.assertIsNotNone(row, message)
        row.opening_balance = float(opening)
        sync_money_fields(row, 'opening_balance', 'opening_balance_minor')
        db.session.commit()
        return row

    def _party(self, name):
        from sqlalchemy import func
        return (CashFlowParty.query
                .filter(func.lower(func.trim(CashFlowParty.name)) == name.strip().lower())
                .first())

    def _add_party(self, name, party_type, phone=''):
        return self.client.post(PARTIES_URL, data={
            'action': 'add_party', 'name': name, 'party_type': party_type,
            'phone': phone, 'note': '', '_csrf_token': self._token(),
        }, follow_redirects=False)

    def _record_money(self, amount, party_name, party_type):
        html = self.client.get(MONEY_CENTER_URL).get_data(as_text=True)
        csrf = re.search(r'name="_csrf_token" value="([^"]+)"', html).group(1)
        key = re.search(r'name="_idempotency_key" value="([^"]+)"', html).group(1)
        return self.client.post(MONEY_CENTER_URL, data={
            'action': 'create_entry', 'direction': 'out',
            'date': _pkt_today().isoformat(),
            'account_id': str(self.cash_id),
            'category_id': str(self.fuel_category_id),
            'amount': amount, 'party_name': party_name, 'party_type': party_type,
            'description': 'parties flow test payment',
            '_csrf_token': csrf, '_idempotency_key': key,
        })

    # ── masters -> Parties directory + Accounts picker ───────────────────────

    def test_masters_sync_into_directory_and_picker(self):
        db.session.add(Supplier(name='Flow Cement Co', phone='0300-1',
                                status='active', is_void=False))
        db.session.add(Subcontractor(name='Flow Sub Works', phone='0300-2'))
        db.session.add(OfficeStaff(staff_code='HDC-OFFICE-900001',
                                   name='Flow Staff Person', phone='0300-3'))
        db.session.commit()

        results = sync_all_master_parties()
        self.assertGreaterEqual(results['suppliers'][0], 1)
        self.assertGreaterEqual(results['subcontractors'][0], 1)
        self.assertGreaterEqual(results['staff'][0], 1)
        self.assertEqual((self._party('Flow Cement Co').party_type), 'supplier')
        self.assertEqual((self._party('Flow Sub Works').party_type), 'subcontractor')
        self.assertEqual((self._party('Flow Staff Person').party_type), 'staff')

        directory = self.client.get(PARTIES_URL)
        self.assertEqual(directory.status_code, 200)
        html = directory.get_data(as_text=True)
        for needle in ('Flow Cement Co', 'Flow Sub Works', 'Flow Staff Person'):
            self.assertIn(needle, html)

        # Idempotent: a second pass creates nothing new.
        again = sync_all_master_parties()
        self.assertEqual(again['suppliers'][0], 0)
        self.assertEqual(again['subcontractors'][0], 0)
        self.assertEqual(again['staff'][0], 0)

    def test_picker_syncs_new_master_without_visiting_parties(self):
        # Directory already has someone in it (so the one-time seed is not
        # what saves us); a brand-new supplier master must still appear in
        # the Accounts picker on the next form render.
        self._add_party('Seed Person', 'other')
        db.session.remove()
        db.session.add(Supplier(name='Late Supplier Ltd', phone='0300-9',
                                status='active', is_void=False))
        db.session.commit()

        html = self.client.get(MONEY_CENTER_URL).get_data(as_text=True)
        self.assertIn('Late Supplier Ltd', html)
        self.assertIsNotNone(self._party('Late Supplier Ltd'))

    # ── Parties -> masters -> Accounts money flow ────────────────────────────

    def test_party_created_supplier_gets_master_and_settles(self):
        resp = self._add_party('Party Supply Co', 'supplier', phone='0300-5')
        self.assertEqual(resp.status_code, 302)
        db.session.remove()

        supplier = (Supplier.query
                    .filter(Supplier.is_void == False)  # noqa: E712
                    .filter(Supplier.name == 'Party Supply Co').first())
        self.assertIsNotNone(supplier, 'supplier party must create a Supplier master')
        self.assertEqual(supplier.status, 'active')

        party = self._party('Party Supply Co')
        self.assertIsNotNone(party)
        supplier_id = int(supplier.id)
        party_id = int(party.id)

        # Paying them through Record Money settles their supplier ledger.
        resp = self._record_money('5,000', 'Party Supply Co', 'supplier')
        self.assertEqual(resp.status_code, 302, resp.get_data(as_text=True)[:400])
        db.session.remove()
        credits = (SupplierLedger.query
                   .filter(SupplierLedger.supplier_id == supplier_id,
                           SupplierLedger.entry_type == 'credit')
                   .all())
        self.assertEqual(len(credits), 1)
        self.assertEqual(float(credits[0].amount), 5000.0)

        # And their party statement shows the same money.
        statement = self.client.get(f'{PARTIES_URL}/{party_id}')
        self.assertEqual(statement.status_code, 200)
        self.assertIn('5,000.00', statement.get_data(as_text=True))

    def test_party_created_staff_and_subcontractor_get_masters(self):
        resp = self._add_party('New Staff Person', 'staff', phone='0300-6')
        self.assertEqual(resp.status_code, 302)
        resp = self._add_party('New Sub Contractor', 'subcontractor', phone='0300-7')
        self.assertEqual(resp.status_code, 302)
        db.session.remove()

        staff = OfficeStaff.query.filter(
            OfficeStaff.name == 'New Staff Person').first()
        self.assertIsNotNone(staff)
        self.assertTrue(staff.staff_code.startswith('HDC-OFFICE-'))

        sub = Subcontractor.query.filter(
            Subcontractor.name == 'New Sub Contractor').first()
        self.assertIsNotNone(sub)

    def test_existing_master_is_not_duplicated(self):
        db.session.add(Supplier(name='Dup Supply', status='active', is_void=False))
        db.session.commit()
        resp = self._add_party('dup supply', 'supplier')
        self.assertEqual(resp.status_code, 302)
        db.session.remove()
        rows = Supplier.query.filter(Supplier.name.ilike('dup supply')).all()
        self.assertEqual(len(rows), 1)

    def test_client_party_creates_no_master(self):
        resp = self._add_party('Just A Client', 'client')
        self.assertEqual(resp.status_code, 302)
        db.session.remove()
        self.assertIsNotNone(self._party('Just A Client'))
        self.assertIsNone(Supplier.query.filter(
            Supplier.name == 'Just A Client').first())


if __name__ == '__main__':
    unittest.main()
