"""Fresh Start Phase 5 — Story layer on /api/v1.

Pins the PRD acceptance: every Phase 3-4 screen's numbers trace to a
story (project / account / party event lists with minor-unit totals
read from the same tables the old pages read), Today queue data
(happened + attention) served enveloped, and global search answering
"where is this record?" — plus the /v2/today page.
"""

from hdc.extensions import db
from hdc.models import (
    Account, AccountTransaction, CashFlowParty, Delivery, MaterialV2,
    OwnerPayment, Project, PurchaseV2, Stage, Supplier, SupplierLedger,
    UsageLogV2,
)
from hdc.utils.dates import _pkt_today
from tests.qa_support import IsolatedAppTest


class ApiV1StoryTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        today = _pkt_today()
        with self.app.app_context():
            acc = Account(name='Phase5 Cash', type='cash',
                          opening_balance=50000.0)
            payer = Account(name='Phase5 Client A/C', type='client')
            sup = Supplier(name='Phase5 Supplier')
            mat = MaterialV2(name='Phase5 Cement', unit='Bags')
            proj = Project(name='Phase5 Site', project_code='P5-01',
                           client='Phase5 Client')
            party = CashFlowParty(name='Phase5 Client')
            db.session.add_all([acc, payer, sup, mat, proj, party])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Slab')
            db.session.add(stg)
            db.session.flush()
            po = PurchaseV2(supplier_id=sup.id, material_id=mat.id,
                            project_id=proj.id, stage_id=stg.id,
                            quantity=10.0, unit_price=500.0,
                            total_amount=5000.0, payment_status='unpaid',
                            date=today, challan_no='CH-5')
            db.session.add(po)
            db.session.flush()
            db.session.add_all([
                Delivery(purchase_id=po.id, material_id=mat.id,
                         project_id=proj.id, stage_id=stg.id,
                         quantity=6.0, date=today),
                UsageLogV2(purchase_id=po.id, material_id=mat.id,
                           project_id=proj.id, stage_id=stg.id,
                           quantity=2.0, cost=1000.0, date=today),
                OwnerPayment(project_id=proj.id, amount=7000.0,
                             date=today),
                SupplierLedger(
                    supplier_id=sup.id, entry_type='debit',
                    amount=5000.0, reference_type='purchase_v2',
                    reference_id=po.id, note='Unpaid purchase'),
                AccountTransaction(
                    date=today, amount=7000.0, type='project_income',
                    from_account_id=payer.id, to_account_id=acc.id,
                    executed_by_account_id=acc.id, project_id=proj.id,
                    party_name='Phase5 Client', category='transfer'),
                AccountTransaction(
                    date=today, amount=1500.0, type='expense_material',
                    from_account_id=acc.id,
                    executed_by_account_id=acc.id, project_id=proj.id,
                    party_name='Phase5 Supplier', category='expense'),
            ])
            db.session.commit()
            self.acc_id = acc.id
            self.sup_id = sup.id
            self.proj_id = proj.id
            self.party_id = party.id
            self.po_id = po.id

    # -- helpers ------------------------------------------------------
    def _get(self, url):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        return resp.get_json()['data']

    # -- Today --------------------------------------------------------
    def test_today_queue(self):
        data = self._get('/api/v1/today')
        self.assertEqual(data['today'], _pkt_today().isoformat())

        happened = data['happened']
        self.assertGreaterEqual(happened['purchases']['count'], 1)
        self.assertGreaterEqual(happened['deliveries']['count'], 1)
        self.assertGreaterEqual(happened['usages']['count'], 1)
        self.assertGreaterEqual(happened['money']['in_minor'], 700000)
        self.assertGreaterEqual(happened['money']['out_minor'], 150000)
        titles = [r['title'] for r in happened['purchases']['rows']]
        self.assertTrue(any('Phase5 Cement' in t for t in titles))

        attention = data['attention']
        # 4 of 10 still to come at Rs 500 = Rs 2,000 at stake.
        self.assertGreaterEqual(
            attention['pending_deliveries']['value_minor'], 200000)
        # The Rs 5,000 unpaid PO shows under unpaid suppliers.
        self.assertGreaterEqual(
            attention['unpaid_suppliers']['value_minor'], 500000)

    # -- Search ---------------------------------------------------------
    def test_global_search(self):
        data = self._get('/api/v1/search?q=Phase5%20Cement')
        labels = [g['label'] for g in data['groups']]
        self.assertIn('Purchase Orders', labels)
        po_group = data['groups'][labels.index('Purchase Orders')]
        self.assertTrue(any(f'PO #{self.po_id}' in r['title']
                            for r in po_group['results']))
        for r in po_group['results']:
            self.assertTrue(r['url'])

        data = self._get('/api/v1/search?q=Phase5%20Site')
        labels = [g['label'] for g in data['groups']]
        self.assertIn('Projects', labels)

        data = self._get('/api/v1/search')
        self.assertEqual(data['groups'], [])

    # -- Stories --------------------------------------------------------
    def test_project_story_traces_numbers(self):
        data = self._get(f'/api/v1/projects/{self.proj_id}/story')
        self.assertEqual(data['entity']['type'], 'project')
        kinds = {e['kind'] for e in data['events']}
        self.assertTrue({'purchase', 'delivery', 'usage'} <= kinds)
        totals = data['totals']
        self.assertEqual(totals['purchased_minor'], 500000)
        self.assertEqual(totals['delivered_minor'], 300000)
        self.assertEqual(totals['used_minor'], 100000)
        self.assertEqual(totals['received_minor'], 700000)

        resp = self.client.get('/api/v1/projects/999999/story')
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.get_json()['error']['code'], 'not_found')

    def test_account_and_party_stories(self):
        data = self._get(f'/api/v1/money/accounts/{self.acc_id}/story')
        self.assertEqual(data['entity']['type'], 'account')
        self.assertGreaterEqual(data['totals']['in_minor'], 700000)
        self.assertGreaterEqual(data['totals']['out_minor'], 150000)
        self.assertGreaterEqual(len(data['events']), 2)

        data = self._get(f'/api/v1/parties/{self.party_id}/story')
        self.assertEqual(data['entity']['type'], 'party')
        self.assertEqual(data['totals']['received_minor'], 700000)

        resp = self.client.get('/api/v1/money/accounts/999999/story')
        self.assertEqual(resp.status_code, 404)
        resp = self.client.get('/api/v1/parties/999999/story')
        self.assertEqual(resp.status_code, 404)

    def test_v2_today_page_renders(self):
        resp = self.client.get('/v2/today')
        self.assertEqual(resp.status_code, 200)
