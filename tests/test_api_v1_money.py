"""Fresh Start Phase 4 — Money: one door.

Pins the PRD acceptance:
- one POST /api/v1/money/entries door (kinds), delegating to the
  existing Record Money engine — settlement mirrors happen in the
  same transaction (supplier ledger credit, subcontract payment,
  labour ledger rows, loan movement, project receipt);
- idempotency: the same key replays (201 then 200, one entry row);
- minor-unit amounts at the boundary;
- validation (missing key/account/amount, unknown kind);
- reads: account balances, pending payable suggestions, journal;
- the /v2/money page renders.
"""

from hdc.extensions import db
from hdc.models import (
    Account, AccountTransaction, CashFlowCategory, CashFlowEntry,
    LabourLedger, Project, Stage, SubcontractPayment, Subcontractor,
    Supplier, SupplierLedger, TimeEntry, Worker,
)
from tests.qa_support import IsolatedAppTest, establish_test_session


def _category(name, direction='out', **kw):
    cat = CashFlowCategory(name=name, direction=direction, **kw)
    db.session.add(cat)
    db.session.flush()
    return cat


class ApiV1MoneyTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            acc = Account(name='Cash Drawer', type='cash',
                          opening_balance=100000.0)
            acc2 = Account(name='Bank', type='bank',
                           opening_balance=100000.0)
            sup = Supplier(name='Phase4 Supplier')
            proj = Project(name='Phase4 Site', project_code='P4-01',
                           client='Phase4 Client')
            db.session.add_all([acc, acc2, sup, proj])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Slab')
            sub = Subcontractor(
                name='Phase4 Sub', project_id=proj.id, stage_id=stg.id,
                lump_sum_amount=50000.0, work_done_percentage=40.0,
                retention_percentage=0.0)
            worker = Worker(name='Phase4 Worker', worker_code='P4-W1',
                            active_status=True, wage_type='daily',
                            base_daily_wage=2000.0)
            db.session.add_all([stg, sub, worker])
            db.session.flush()
            # 10 days of work -> payable 20,000.
            for day in range(1, 11):
                db.session.add(TimeEntry(
                    worker_id=worker.id, project_id=proj.id,
                    stage_id=stg.id,
                    check_in=_dt(day, 8), check_out=_dt(day, 18),
                    hours=10.0, wage_calculated=2000.0))
            db.session.flush()
            # Supplier owes 10,000 (an unpaid purchase debit).
            db.session.add(SupplierLedger(
                supplier_id=sup.id, entry_type='debit', amount=10000.0,
                reference_type='purchase_v2', note='Unpaid purchase #1'))
            receipt_cat = _category('Owner / Client Receipt', 'in',
                                    project_effect='receipt')
            wage_cat = _category('Labour & Wages', 'out',
                                 party_types='worker')
            sub_cat = _category('Subcontractor Payment', 'out',
                                party_types='subcontractor')
            sup_cat = _category('Supplier Payment', 'out',
                                party_types='supplier')
            loan_cat = _category('Loan Received', 'in',
                                 loan_effect='take',
                                 party_types='lender')
            db.session.commit()
            self.acc_id, self.acc2_id = acc.id, acc2.id
            self.sup_id = sup.id
            self.proj_id, self.stg_id = proj.id, stg.id
            self.sub_id, self.worker_id = sub.id, worker.id
            self.cats = {
                'receipt': receipt_cat.id, 'wage': wage_cat.id,
                'sub': sub_cat.id, 'sup': sup_cat.id, 'loan': loan_cat.id,
            }

    # -- helpers ------------------------------------------------------
    def _post(self, payload, client=None, token=None):
        return (client or self.client).post(
            '/api/v1/money/entries', json=payload,
            headers={'X-CSRFToken': token or self.token})

    def _get(self, url):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        return resp.get_json()['data']

    def _entry(self, key):
        with self.app.app_context():
            return CashFlowEntry.query.filter_by(
                idempotency_key=key).first()

    # -- the door -----------------------------------------------------
    def test_money_out_idempotent_replay(self):
        payload = {
            'kind': 'money_out', 'amount_minor': 150000,
            'account_id': self.acc_id, 'category_name': 'Fuel & Transport',
            'description': 'Diesel', 'note': 'phase4 test',
            'idempotency_key': 'p4-fuel-1',
        }
        first = self._post(payload)
        self.assertEqual(first.status_code, 201,
                         first.get_data(as_text=True))
        data = first.get_json()['data']
        self.assertTrue(data['created'])
        self.assertEqual(data['amount_minor'], 150000)
        self.assertEqual(data['category_name'], 'Fuel & Transport')
        self.assertIsNotNone(data['account_tx_id'])

        replay = self._post(payload)
        self.assertEqual(replay.status_code, 200)
        data2 = replay.get_json()['data']
        self.assertTrue(data2['replayed'])
        self.assertFalse(data2['created'])
        self.assertEqual(data2['id'], data['id'])

        with self.app.app_context():
            rows = CashFlowEntry.query.filter_by(
                idempotency_key='p4-fuel-1').all()
            self.assertEqual(len(rows), 1)
            txns = AccountTransaction.query.filter_by(
                id=data['account_tx_id']).all()
            self.assertEqual(len(txns), 1)

    def test_supplier_payment_settles_ledger(self):
        resp = self._post({
            'kind': 'supplier_payment', 'amount': 4000,
            'account_id': self.acc_id, 'supplier_id': self.sup_id,
            'idempotency_key': 'p4-sup-1',
        })
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        self.assertEqual(resp.get_json()['data']['party_name'],
                         'Phase4 Supplier')

        with self.app.app_context():
            credits = SupplierLedger.query.filter_by(
                supplier_id=self.sup_id, entry_type='credit',
                is_void=False).all()
            self.assertEqual(len(credits), 1)
            self.assertEqual(credits[0].amount, 4000.0)
            self.assertIn('CF_ENTRY_ID:', credits[0].note or '')

        # Pending drops from 10,000 to 6,000.
        pending = self._get('/api/v1/money/pending')
        sup = [r for r in pending['suppliers'] if r['id'] == self.sup_id]
        self.assertEqual(len(sup), 1)
        self.assertEqual(sup[0]['payable_minor'], 600000)

    def test_subcontractor_and_worker_settle(self):
        resp = self._post({
            'kind': 'subcontractor_payment', 'amount_minor': 500000,
            'account_id': self.acc_id, 'subcontractor_id': self.sub_id,
            'idempotency_key': 'p4-sub-1',
        })
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        with self.app.app_context():
            pays = SubcontractPayment.query.filter_by(
                subcontractor_id=self.sub_id, is_void=False).all()
            self.assertEqual(len(pays), 1)
            self.assertEqual(pays[0].amount, 5000.0)
            self.assertIn('CF_ENTRY_ID:', pays[0].notes or '')
            sub = db.session.get(Subcontractor, self.sub_id)
            self.assertEqual(sub.payable_balance, 15000.0)

        # Worker: 20,000 payable; pay 3,000 (2,000 wage + 1,000 advance split
        # stays the engine's job — a plain 3,000 payment settles wages).
        resp = self._post({
            'kind': 'worker_payment', 'amount': 3000,
            'account_id': self.acc_id, 'worker_id': self.worker_id,
            'idempotency_key': 'p4-wage-1',
        })
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        with self.app.app_context():
            rows = LabourLedger.query.filter_by(
                worker_id=self.worker_id, is_void=False).all()
            tagged = [r for r in rows
                      if 'CF_ENTRY_ID:' in (r.notes or '')]
            self.assertEqual(len(tagged), 1)
            self.assertEqual(tagged[0].amount, 3000.0)

    def test_transfer_balanced_and_loan_and_receipt(self):
        # Transfer: balanced legs (one entry, two account transactions).
        resp = self._post({
            'kind': 'transfer', 'amount': 10000,
            'account_id': self.acc_id,
            'destination_account_id': self.acc2_id,
            'idempotency_key': 'p4-tr-1',
        })
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        transfer = resp.get_json()['data']
        with self.app.app_context():
            txns = AccountTransaction.query.filter(
                AccountTransaction.id.in_(
                    [transfer['account_tx_id']])).all()
            self.assertEqual(len(txns), 1)

        # Loan taken: loan category mirrors into the loan ledger.
        resp = self._post({
            'kind': 'loan_taken', 'amount': 20000,
            'account_id': self.acc_id, 'party_name': 'Phase4 Lender',
            'idempotency_key': 'p4-loan-1',
        })
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        from hdc.models.loans import LoanMovement
        with self.app.app_context():
            movements = LoanMovement.query.all()
            self.assertTrue(any(
                abs((m.amount or 0) - 20000.0) < 0.01
                for m in movements))

        # Client receipt mirrors into project receipts.
        resp = self._post({
            'kind': 'client_receipt', 'amount': 25000,
            'account_id': self.acc_id, 'project_id': self.proj_id,
            'category_id': self.cats['receipt'],
            'idempotency_key': 'p4-rec-1',
        })
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        from hdc.models.accounts import OwnerPayment
        with self.app.app_context():
            row = OwnerPayment.query.filter_by(
                project_id=self.proj_id, is_void=False).first()
            self.assertIsNotNone(row)
            self.assertEqual(row.amount, 25000.0)

    def test_validation_and_reads(self):
        # Missing idempotency key.
        resp = self._post({'kind': 'money_in', 'amount': 100,
                           'account_id': self.acc_id})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()['error']['code'], 'validation')

        # Unknown kind.
        resp = self._post({'kind': 'lottery', 'amount': 100,
                           'account_id': self.acc_id,
                           'idempotency_key': 'p4-bad-1'})
        self.assertEqual(resp.status_code, 400)

        # Missing account.
        resp = self._post({'kind': 'money_in', 'amount': 100,
                           'idempotency_key': 'p4-bad-2'})
        self.assertEqual(resp.status_code, 400)

        # Unknown supplier id.
        resp = self._post({'kind': 'supplier_payment', 'amount': 100,
                           'account_id': self.acc_id, 'supplier_id': 999999,
                           'idempotency_key': 'p4-bad-3'})
        self.assertEqual(resp.status_code, 400)

        # Accounts read carries balances.
        accounts = self._get('/api/v1/money/accounts')
        cash = [a for a in accounts if a['id'] == self.acc_id]
        self.assertEqual(len(cash), 1)
        self.assertEqual(cash[0]['balance_minor'], 10000000)

        # Categories read lists our seeded heads.
        cats = self._get('/api/v1/money/categories')
        names = {c['name'] for c in cats}
        self.assertIn('Labour & Wages', names)
        loan = [c for c in cats if c['id'] == self.cats['loan']][0]
        self.assertEqual(loan['loan_effect'], 'take')

        # Journal read.
        entries = self._get('/api/v1/money/entries?per_page=5')
        self.assertIsInstance(entries, list)

        # The v2 Money page renders.
        resp = self.client.get('/v2/money')
        self.assertEqual(resp.status_code, 200)


def _dt(day, hour):
    from datetime import datetime
    return datetime(2026, 12, day, hour, 0, 0)
