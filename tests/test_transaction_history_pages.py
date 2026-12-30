#!/usr/bin/env python3
"""Regression tests for the Transaction History surfaces (500 reports).

The register page used to load EVERY matching cash-flow entry
(``limit=None``) and total/paginate in Python; the per-account ledger
rendered its entire history into one multi-megabyte page.  On the small
production server both eventually timed out and returned 500 -- exactly
when the operator opened Transaction History to delete mistaken entries.

Covered here:
  * register pagination + SQL summary stay identical to the old
    load-everything semantics (incl. void rows in totals, NULL-minor rows);
  * account ledger pagination keeps running balances bit-identical;
  * deleting from Transaction History / All Entries cascades cleanly to the
    worker ledger, the account transaction and balances -- including after
    a refused partial cleanup attempt in the Worker Ledger.

Run with:
    HDC_BOOTSTRAP_ADMIN_PASSWORD='Admin@1234' \
        python -m unittest tests.test_transaction_history_pages -v
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

os.environ.setdefault('HDC_ENV', 'test')
os.environ.setdefault('HDC_SECRET_KEY', 'unit-test-secret')
os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Admin@1234')

from qa_support import create_test_app                                      # noqa: E402
from hdc.extensions import db                                      # noqa: E402
from hdc.models.accounts import Account, AccountTransaction         # noqa: E402
from hdc.models.cashflow import CashFlowEntry                       # noqa: E402
from hdc.models.projects import Project                             # noqa: E402
from hdc.models.workforce import LabourLedger, TimeEntry, Worker    # noqa: E402
from hdc.services.cashflow_register import (                        # noqa: E402
    register_filtered_count, register_rows, register_summary,
    register_summary_for_filters, save_cf_category,
)
from hdc.utils.dates import _pkt_today                              # noqa: E402
from hdc.utils.money import sync_money_fields, to_minor             # noqa: E402

ADMIN_PASSWORD = os.environ['HDC_BOOTSTRAP_ADMIN_PASSWORD']
REGISTER_URL = '/hdc/accounts/cashflow/register'
MONEY_CENTER_URL = '/hdc/accounts/money-center'


class TransactionHistoryPagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hdc-thp-')
        self.app = create_test_app({
            'HDC_INSTANCE_DIR': self.tmp.name,
            'TESTING': True,
        })
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.client = self.app.test_client()
        self._login()

        self.cash = self._account('THP Company Cash', 'cash', 10000000.0)
        self.project = Project(project_code='THP-1', name='THP Project',
                               client='THP Client', status='Active',
                               contract_type='lump_sum', owner_lump_sum=1000000)
        db.session.add(self.project)
        db.session.flush()
        self.labour_category, _ = save_cf_category(
            'Labour & Wages', direction='out', party_mode='optional',
            project_mode='optional', party_types='worker')
        self.fuel_category, _ = save_cf_category(
            'Fuel & Transport', direction='out', party_mode='optional',
            project_mode='optional', party_types='')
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

    def _make_worker(self, code, name, earned=10000.0):
        from hdc.models.workforce import WorkerTrade
        if not WorkerTrade.query.filter_by(name='Mason').first():
            db.session.add(WorkerTrade(name='Mason', active_status=True))
            db.session.flush()
        w = Worker(worker_code=code, name=name, role_type='Mason',
                   wage_type='daily', base_daily_wage=1500, active_status=True)
        db.session.add(w)
        db.session.flush()
        now = datetime.now()
        db.session.add(TimeEntry(
            worker_id=w.id, project_id=self.project.id,
            check_in=now - timedelta(hours=8), check_out=now,
            hours=8, wage_calculated=float(earned), is_void=False))
        db.session.commit()
        return w.id

    def _seed_register_entries(self, count=130):
        """Bulk-insert register entries: mixed direction/void, +1 NULL-minor row."""
        base = datetime(2025, 1, 1, 9, 0, 0)
        rows = []
        for i in range(count):
            direction = ('in' if i % 5 == 0 else 'out' if i % 7 else 'transfer')
            amount = 1000.0 + (i % 500) + 0.25
            rows.append(CashFlowEntry(
                direction=direction, amount=amount, amount_minor=to_minor(amount),
                account_id=self.cash.id,
                destination_account_id=(self.cash.id if direction == 'transfer' else None),
                category_id=(self.labour_category.id if direction == 'out'
                             else self.fuel_category.id),
                date_posted=base + timedelta(days=i % 300, minutes=i),
                description=f'bulk entry {i}', party_name='THP Party',
                is_void=(i % 13 == 0), created_by='admin'))
        # Legacy row whose minor mirror was never backfilled.
        rows.append(CashFlowEntry(
            direction='in', amount=250.0, amount_minor=None,
            account_id=self.cash.id, category_id=self.fuel_category.id,
            date_posted=base + timedelta(days=301),
            description='legacy null-minor row', party_name='THP Party',
            is_void=False, created_by='admin'))
        db.session.add_all(rows)
        db.session.commit()
        return rows

    def _page_entry_ids(self, url):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, url)
        html = resp.get_data(as_text=True)
        return [int(x) for x in re.findall(r'>#(\d+)<', html)], html

    def _record_money_labour(self, worker_id, amount='2000', tip='300', advance='200'):
        """Post a Record Money Labour & Wages entry; return the CashFlowEntry."""
        html = self.client.get(MONEY_CENTER_URL).get_data(as_text=True)
        csrf = re.search(r'name="_csrf_token" value="([^"]+)"', html).group(1)
        key = re.search(r'name="_idempotency_key" value="([^"]+)"', html).group(1)
        resp = self.client.post(MONEY_CENTER_URL, data={
            'action': 'create_entry', 'direction': 'out',
            'date': _pkt_today().isoformat(),
            'account_id': str(self.cash.id),
            'category_id': str(self.labour_category.id),
            'worker_id': str(worker_id), 'amount': amount,
            'tip_amount': tip, 'advance_amount': advance,
            'project_id': str(self.project.id),
            'description': 'mistaken payment (test)',
            '_csrf_token': csrf, '_idempotency_key': key,
        })
        self.assertEqual(resp.status_code, 302, resp.get_data(as_text=True)[:500])
        db.session.remove()
        entry = CashFlowEntry.query.order_by(CashFlowEntry.id.desc()).first()
        self.assertIsNotNone(entry)
        # Detached-safe snapshot (the session was removed above).
        return SimpleNamespace(id=entry.id, account_tx_id=entry.account_tx_id)

    def _payable(self, worker_id):
        from hdc.services.ledger import _worker_payable_snapshot
        return float((_worker_payable_snapshot(worker_id) or {}).get('payable') or 0)

    # ── register pagination / summary ────────────────────────────────────────

    def test_sql_summary_matches_python_summary(self):
        self._seed_register_entries()
        oracle = register_summary(register_rows(limit=None))
        self.assertEqual(register_summary_for_filters(), oracle)
        self.assertEqual(
            register_summary_for_filters(direction='out'),
            register_summary(register_rows(direction='out', limit=None)))
        self.assertEqual(register_filtered_count(), oracle['count'])
        self.assertEqual(
            register_filtered_count(include_void=False),
            oracle['count'] - oracle['void_count'])

    def test_register_pages_are_bounded_and_in_order(self):
        self._seed_register_entries()
        live = register_rows(include_void=False, limit=None)
        ids_p1, html1 = self._page_entry_ids(REGISTER_URL)
        self.assertEqual(ids_p1, [r.id for r in live[:50]])
        self.assertRegex(html1, r'Page\s*<strong>1</strong>\s*of\s*<strong>3</strong>')  # 121 live / 50



        ids_p2, _ = self._page_entry_ids(REGISTER_URL + '?page=2')
        self.assertEqual(ids_p2, [r.id for r in live[50:100]])

        ids_last, _ = self._page_entry_ids(REGISTER_URL + '?page=999')
        self.assertEqual(ids_last, [r.id for r in live[100:]])

    def test_register_show_void_changes_pages_not_summary(self):
        self._seed_register_entries()
        all_rows = register_rows(limit=None)
        void_ids = {r.id for r in all_rows if r.is_void}
        self.assertTrue(void_ids)

        live_page, html_live = self._page_entry_ids(REGISTER_URL)
        self.assertFalse(set(live_page) & void_ids)

        void_page, html_void = self._page_entry_ids(REGISTER_URL + '?show_void=yes')
        self.assertTrue(set(void_page) & void_ids)
        self.assertEqual(void_page, [r.id for r in all_rows[:50]])

        # Summary spans the whole filtered set either way (assistant checked
        # against the SQL twin; here the rendered total must be identical).
        summary = register_summary(all_rows)
        needle = f"{summary['total_out']:,.2f}"
        self.assertIn(needle, html_live)
        self.assertIn(needle, html_void)

    # ── account ledger pagination ────────────────────────────────────────────

    def test_account_ledger_pages_keep_running_balances(self):
        from hdc.services.accounts import _account_ledger_rows
        account = self._account('THP Ledger Acc', 'cash', 1000.0)
        other = self._account('THP Counter Acc', 'cash', 0.0)
        base = datetime(2025, 1, 1, 9, 0, 0)
        for i in range(230):
            amount = 100.0 + i  # unique amounts act as row markers
            outgoing = (i % 2 == 0)
            db.session.add(AccountTransaction(
                date=(base + timedelta(days=i // 24)).date(),
                amount=amount, amount_minor=to_minor(amount),
                category='general',
                type='expense_general' if outgoing else 'client_payment',
                from_account_id=(account.id if outgoing else other.id),
                to_account_id=(other.id if outgoing else account.id),
                executed_by_account_id=(account.id if outgoing else other.id),
                party_name='THP Party', is_void=False,
                created_at=base + timedelta(hours=i)))
        db.session.commit()

        with self.app.test_request_context(f'/hdc/accounts/{account.id}/ledger'):
            full_rows = _account_ledger_rows(account.id)
        self.assertEqual(len(full_rows), 230)
        first_amount = f"{full_rows[0]['current_amount']:,.2f}"
        last_amount = f"{full_rows[-1]['current_amount']:,.2f}"
        mid_balance = f"{full_rows[150]['running_balance']:,.2f}"

        r1 = self.client.get(f'/hdc/accounts/{account.id}/ledger')
        self.assertEqual(r1.status_code, 200)
        html1 = r1.get_data(as_text=True)
        self.assertRegex(html1, r'of\s*<strong>230</strong>\s*ledger entries')
        self.assertIn(first_amount, html1)
        self.assertNotIn(last_amount, html1)

        r3 = self.client.get(f'/hdc/accounts/{account.id}/ledger?page=3')
        self.assertEqual(r3.status_code, 200)
        html3 = r3.get_data(as_text=True)
        self.assertIn(last_amount, html3)
        # Running balance on page 2 must be the full-history figure.
        r2 = self.client.get(f'/hdc/accounts/{account.id}/ledger?page=2')
        self.assertIn(mid_balance, r2.get_data(as_text=True))

    # ── graceful cleanup from Transaction History / All Entries ─────────────

    def test_register_void_after_refused_worker_void_cleans_everything(self):
        worker_id = self._make_worker('THP-W1', 'THP Worker One')
        payable_before = self._payable(worker_id)
        entry = self._record_money_labour(worker_id)
        mirrors = (LabourLedger.query
                   .filter(LabourLedger.notes.like(f'%CF_ENTRY_ID:{entry.id}%'))
                   .all())
        self.assertTrue(mirrors, 'Record Money entry must mirror worker rows')
        self.assertLess(self._payable(worker_id), payable_before)
        mirror_id = mirrors[0].id

        # Partial cleanup attempt in the Worker Ledger is refused by design
        # (the cash lives in Record Money) -- and must not break anything.
        resp = self.client.post(
            f'/hdc/workers/{worker_id}/ledger/{mirror_id}/void',
            data={'_csrf_token': self._token(), 'void_reason': 'mistake'},
            follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        db.session.remove()
        self.assertFalse(LabourLedger.query.get(mirror_id).is_void)

        # Deleting from Transaction History cleans the whole chain.
        resp = self.client.post(REGISTER_URL, data={
            'action': 'void_entry', 'entry_id': str(entry.id),
            'reason': 'entered by mistake', '_csrf_token': self._token(),
        }, follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        db.session.remove()

        entry = CashFlowEntry.query.get(entry.id)
        self.assertTrue(entry.is_void)
        self.assertTrue(AccountTransaction.query.get(entry.account_tx_id).is_void)
        for row in LabourLedger.query.filter(
                LabourLedger.notes.like(f'%CF_ENTRY_ID:{entry.id}%')).all():
            self.assertTrue(row.is_void, f'mirror row {row.id} not voided')
        self.assertEqual(self._payable(worker_id), payable_before)

    def test_entries_void_of_record_money_txn_cleans_everything(self):
        worker_id = self._make_worker('THP-W2', 'THP Worker Two')
        payable_before = self._payable(worker_id)
        entry = self._record_money_labour(worker_id)

        # All Entries' Void button posts to /hdc/accounts.
        resp = self.client.post('/hdc/accounts', data={
            'action': 'void_transaction',
            'transaction_id': str(entry.account_tx_id),
            'void_reason': 'mistaken entry', '_csrf_token': self._token(),
        }, follow_redirects=False)
        self.assertEqual(resp.status_code, 302)
        db.session.remove()

        entry = CashFlowEntry.query.get(entry.id)
        self.assertTrue(entry.is_void)
        for row in LabourLedger.query.filter(
                LabourLedger.notes.like(f'%CF_ENTRY_ID:{entry.id}%')).all():
            self.assertTrue(row.is_void, f'mirror row {row.id} not voided')
        self.assertEqual(self._payable(worker_id), payable_before)

        # And Transaction History still renders afterwards.
        resp = self.client.get(REGISTER_URL + '?show_void=yes')
        self.assertEqual(resp.status_code, 200)

    def test_void_of_unknown_transaction_is_graceful_not_500(self):
        resp = self.client.post('/hdc/accounts', data={
            'action': 'void_transaction', 'transaction_id': '999999',
            'void_reason': 'diag', '_csrf_token': self._token(),
        }, follow_redirects=False)
        self.assertEqual(resp.status_code, 302)


if __name__ == '__main__':
    unittest.main()
