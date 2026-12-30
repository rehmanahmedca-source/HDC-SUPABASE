#!/usr/bin/env python3
"""Speed guards for the Accounts tabs (500s on the production server).

The Accounts pages timed out (HTTP 500) in production because several of
them did unbounded work per render: whole-history Python walks for running
balances, per-row lazy loads, full master-table syncs on every picker
render, and unbounded finding/party lists.  These tests pin the *correct*
behaviour of the bounded replacements:

* SQL running balances == the old brute-force Python walk, row for row.
* The SQL-paginated account ledger == the legacy full-history list
  (same order, same balances), page clamping included.
* Reconciliation findings still count every mismatch while the rendered
  lists are capped (and flagged truncated).
* The parties sync probe: a new master name still files a party; a
  steady-state sync creates nothing.
* The parties directory caps rendered rows but keeps honest counts.
* The All Entries page issues a bounded number of queries even with many
  subcontractors linked to stages/projects (no per-row lazy loads).

Run with:
    HDC_BOOTSTRAP_ADMIN_PASSWORD='Admin@1234' \\
        python -m unittest tests.test_accounts_page_speed_guards -v
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

os.environ.setdefault('HDC_ENV', 'test')
os.environ.setdefault('HDC_SECRET_KEY', 'unit-test-secret')
os.environ.setdefault('HDC_BOOTSTRAP_ADMIN_PASSWORD', 'Admin@1234')

from qa_support import create_test_app                                      # noqa: E402
from hdc.extensions import db                                      # noqa: E402
from hdc.models.accounts import AccountTransaction                  # noqa: E402
from hdc.models.cashflow import CashFlowParty                       # noqa: E402
from hdc.models.materials import Supplier                           # noqa: E402
from hdc.models.projects import Project, Stage                      # noqa: E402
from hdc.models.subcontract import Subcontractor                    # noqa: E402
from hdc.models.workforce import Worker                             # noqa: E402
from hdc.services.accounts import (                                 # noqa: E402
    _account_ledger_page, _account_ledger_rows,
    _account_running_balance_rows, _accounts_reconciliation_findings,
    _create_account,
)
from hdc.services.parties import build_party_directory, sync_all_master_parties  # noqa: E402
from hdc.utils.dates import _pkt_today                              # noqa: E402
from hdc.utils.money import to_minor                                # noqa: E402

ADMIN_PASSWORD = os.environ['HDC_BOOTSTRAP_ADMIN_PASSWORD']
TODAY = _pkt_today()


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hdc-speed-')
        self.app = create_test_app({'HDC_INSTANCE_DIR': self.tmp.name, 'TESTING': True})
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.client = self.app.test_client()
        self._login()
        self.cash, msg = _create_account('Speed Cash', 'cash', opening_balance=100000.0)
        self.assertIsNotNone(self.cash, msg)
        self.bank, msg = _create_account('Speed Bank', 'bank', opening_balance=50000.0,
                                         bank_name='Speed Bank', account_number='PK00-SPD')
        self.assertIsNotNone(self.bank, msg)
        self.cash_id, self.bank_id = int(self.cash.id), int(self.bank.id)
        db.session.commit()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.ctx.pop()
        self.tmp.cleanup()

    def _login(self):
        self.client.get('/hdc/login')
        with self.client.session_transaction() as session:
            token = session['_csrf_token']
        resp = self.client.post('/hdc/login', data={
            'username': 'admin', 'password': ADMIN_PASSWORD, '_csrf_token': token})
        self.assertEqual(resp.status_code, 302)

    def _txn(self, frm, to, amount, day_offset=0, is_void=False, **kw):
        return AccountTransaction(
            date=TODAY - timedelta(days=day_offset), amount=float(amount),
            amount_minor=to_minor(amount), type=kw.pop('type', 'party_payment'),
            from_account_id=frm, to_account_id=to, executed_by_account_id=frm,
            category='expense', party_name='Guard Party', is_void=is_void, **kw)


class RunningBalanceEquivalenceTest(_Base):
    """SQL window balances must equal the old whole-history Python walk."""

    def test_sql_running_balance_matches_brute_force(self):
        rows = []
        # Deterministic mix: in/out/transfer/self-transfer/void/unrelated.
        patterns = [
            (self.cash_id, None, 1000.0, False),
            (self.bank_id, self.cash_id, 2500.0, False),
            (self.cash_id, self.bank_id, 400.0, False),
            (self.cash_id, self.cash_id, 700.0, False),   # self-transfer: net 0
            (self.cash_id, None, 999.0, True),            # void: excluded
            (self.bank_id, None, 1234.0, False),          # unrelated to cash
            (self.cash_id, None, 50.0, False),
        ]
        for i in range(70):
            frm, to, amt, void = patterns[i % len(patterns)]
            rows.append(self._txn(frm, to, amt + (i % 7), day_offset=70 - i,
                                  is_void=void))
        db.session.add_all(rows)
        db.session.commit()
        db.session.expire_all()

        page_rows = AccountTransaction.query.order_by(AccountTransaction.id.desc()).limit(50).all()
        got = _account_running_balance_rows(page_rows, account_id=self.cash_id)

        # Brute-force twin of the pre-fix algorithm.
        ordered = sorted(
            (r for r in AccountTransaction.query.all()
             if not r.is_void and self.cash_id in (r.from_account_id, r.to_account_id)),
            key=lambda r: (r.date, r.id))
        bal = 100000.0  # cash opening
        expected = {}
        for r in ordered:
            if r.from_account_id == self.cash_id:
                bal -= float(r.amount or 0.0)
            if r.to_account_id == self.cash_id:
                bal += float(r.amount or 0.0)
            expected[int(r.id)] = float(bal)

        for r in page_rows:
            self.assertEqual(got[int(r.id)], expected.get(int(r.id)),
                             f'balance mismatch on txn {r.id}')
        # Void / unrelated rows map to None, exactly like the old .get() did.
        self.assertTrue(any(v is None for v in got.values()))


class LedgerPageEquivalenceTest(_Base):
    """_account_ledger_page must reproduce the legacy full list exactly."""

    def test_pages_concatenate_to_full_ledger(self):
        rows = []
        base_dt = datetime(2025, 1, 1, 9, 0, 0)
        for i in range(230):
            frm, to = ((self.bank_id, self.cash_id) if i % 3 == 0
                       else (self.cash_id, self.bank_id if i % 5 == 0 else None))
            row = self._txn(frm, to, 100.0 + (i % 13), day_offset=230 - i,
                            is_void=(i % 31 == 0),
                            type='party_receipt' if to == self.cash_id else 'party_payment')
            # A few rows carry no created_at (SQL COALESCE path must match
            # the Python fallback-to-date-midnight path).
            row.created_at = None if i % 17 == 0 else base_dt + timedelta(minutes=i)
            rows.append(row)
        db.session.add_all(rows)
        db.session.commit()
        db.session.expire_all()

        with self.app.test_request_context('/'):
            full = _account_ledger_rows(self.cash_id)
            self.assertEqual(len(full), 230)

            gathered = []
            for page in (1, 2, 3):
                page_rows, total, clamped = _account_ledger_page(self.cash_id, page=page, per_page=100)
                self.assertEqual(total, 230)
                self.assertEqual(clamped, page)
                gathered.extend(page_rows)
            self.assertEqual([r['id'] for r in gathered], [r['id'] for r in full])
            self.assertEqual([r['running_balance'] for r in gathered],
                             [r['running_balance'] for r in full])

            # Out-of-range page clamps to the last page instead of emptying.
            _rows, _total, clamped = _account_ledger_page(self.cash_id, page=99, per_page=100)
            self.assertEqual(clamped, 3)


class FindingsCapTest(_Base):
    """Totals count everything; rendered lists are capped and flagged."""

    def test_orphan_list_capped_but_total_exact(self):
        rows = [self._txn(self.cash_id, None, 500.0 + i,
                          source_type='expense', source_id=900000 + i)
                for i in range(505)]
        db.session.add_all(rows)
        db.session.commit()
        db.session.expire_all()

        with self.app.test_request_context('/'):
            findings = _accounts_reconciliation_findings()
        self.assertEqual(findings['totals']['orphan_txns'], 505)
        self.assertEqual(len(findings['orphan_txns']), 500)
        self.assertTrue(findings['truncated'])

    def test_clean_books_not_truncated(self):
        db.session.add(self._txn(self.cash_id, None, 100.0))
        db.session.commit()
        with self.app.test_request_context('/'):
            findings = _accounts_reconciliation_findings()
        self.assertFalse(findings['truncated'])


class PartiesProbeTest(_Base):
    """The anti-join fast path must not lose genuinely new people."""

    def test_new_masters_file_then_steady_state_is_noop(self):
        db.session.add(Supplier(name='Probe Supplier', status='active', is_void=False))
        db.session.commit()
        results = sync_all_master_parties()
        db.session.commit()
        self.assertGreaterEqual(int(results['suppliers'][0] or 0), 1)
        filed = CashFlowParty.query.filter_by(name='Probe Supplier').first()
        self.assertIsNotNone(filed)

        # Steady state: nothing new created anywhere.
        again = sync_all_master_parties()
        self.assertTrue(all(int(v[0] or 0) == 0 for v in again.values()), again)

        # A worker created afterwards still gets filed on the next sync.
        db.session.add(Worker(worker_code='PW-1', name='Probe Worker', active_status=True))
        db.session.commit()
        third = sync_all_master_parties()
        db.session.commit()
        self.assertGreaterEqual(int(third['workers'][0] or 0), 1)
        self.assertIsNotNone(CashFlowParty.query.filter_by(name='Probe Worker').first())

    def test_directory_caps_rows_but_counts_all(self):
        db.session.add_all([
            CashFlowParty(name=f'Cap Party {i:03d}', party_type='other', is_active=True)
            for i in range(260)])
        db.session.commit()
        db.session.expire_all()

        directory = build_party_directory()
        self.assertEqual(len(directory['rows']), 250)
        self.assertGreaterEqual(directory['rows_matched'], 260)
        self.assertTrue(directory['rows_truncated'])
        self.assertGreaterEqual(directory['counts']['all'], 260)

        narrowed = build_party_directory(search='Cap Party 001')
        self.assertEqual(narrowed['rows_matched'], 1)
        self.assertFalse(narrowed['rows_truncated'])


class EntriesQueryBudgetTest(_Base):
    """All Entries must not degrade into per-subcontractor lazy loads."""

    def test_entries_page_query_count_bounded_with_linked_subcontractors(self):
        from sqlalchemy import event

        project = Project(project_code='SPD-1', name='Speed Project', client='Speed Client',
                          status='Active', contract_type='lump_sum', owner_lump_sum=100000)
        db.session.add(project)
        db.session.flush()
        stage = Stage(project_id=project.id, name='Speed Stage')
        db.session.add(stage)
        db.session.flush()
        db.session.add_all([
            Subcontractor(name=f'Eager Sub {i:02d}', contract_type='lump_sum',
                          active_status=True, project_id=project.id, stage_id=stage.id)
            for i in range(40)])
        db.session.add(self._txn(self.cash_id, None, 100.0))
        db.session.commit()
        db.session.expire_all()

        counter = {'n': 0}

        @event.listens_for(db.engine, 'before_cursor_execute')
        def _count(conn, cursor, statement, parameters, context, executemany):
            counter['n'] += 1

        try:
            resp = self.client.get('/hdc/accounts/entries')
        finally:
            event.remove(db.engine, 'before_cursor_execute', _count)
        self.assertEqual(resp.status_code, 200)
        # With per-row lazy loads this fixture alone adds ~80 queries
        # (40 stage_rel + up to 40 project).  Bounded eager loading keeps
        # the whole page in the low dozens.
        self.assertLessEqual(counter['n'], 60,
                             f'entries page issued {counter["n"]} queries')
        # And the eager-loaded labels still carry stage/project scope.
        self.assertIn('Speed Stage', resp.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
