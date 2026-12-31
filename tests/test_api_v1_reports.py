"""Fresh Start Phase 6 — Reports & parity.

Pins: reconciliation explains Purchased/Delivered/Used gaps per PO
(awaiting delivery, unused stock, negative stock) with totals that
trace to the fixture to the paisa; supplier summary ties purchased
to billed/paid/payable from the ledger (voided rows excluded);
supplier statement running balance ends at the ledger balance;
project statement totals equal the project story totals (one
fetcher, two shapes); CSV/XLSX exports generated from the same
builders; /v2/reports renders.
"""

from hdc.extensions import db
from hdc.models import (
    Delivery, Expense, MaterialV2, OwnerPayment, Project, PurchaseV2,
    Stage, SubcontractPayment, Subcontractor, Supplier, SupplierLedger,
    UsageLogV2,
)
from hdc.utils.dates import _pkt_today
from tests.qa_support import IsolatedAppTest


class ApiV1ReportsTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        today = _pkt_today()
        with self.app.app_context():
            sup = Supplier(name='Phase6 Supplier')
            mat = MaterialV2(name='Phase6 Cement', unit='Bags')
            proj = Project(name='Phase6 Site', project_code='P6-01',
                           client='Phase6 Client')
            db.session.add_all([sup, mat, proj])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Slab')
            sub = Subcontractor(name='Phase6 Sub', project_id=proj.id,
                                stage_id=stg.id, lump_sum_amount=10000.0)
            db.session.add_all([stg, sub])
            db.session.flush()

            # PO1: fully delivered, partly used -> unused_stock gap.
            po1 = PurchaseV2(supplier_id=sup.id, material_id=mat.id,
                             project_id=proj.id, stage_id=stg.id,
                             quantity=10.0, unit_price=500.0,
                             total_amount=5000.0, payment_status='unpaid',
                             date=today)
            # PO2: part delivered, usage beyond delivered
            #      -> awaiting_delivery + negative_stock gaps.
            po2 = PurchaseV2(supplier_id=sup.id, material_id=mat.id,
                             project_id=proj.id, stage_id=stg.id,
                             quantity=20.0, unit_price=300.0,
                             total_amount=6000.0, payment_status='unpaid',
                             date=today)
            db.session.add_all([po1, po2])
            db.session.flush()
            db.session.add_all([
                Delivery(purchase_id=po1.id, material_id=mat.id,
                         project_id=proj.id, stage_id=stg.id,
                         quantity=10.0, date=today),
                UsageLogV2(purchase_id=po1.id, material_id=mat.id,
                           project_id=proj.id, stage_id=stg.id,
                           quantity=4.0, cost=2000.0, date=today),
                Delivery(purchase_id=po2.id, material_id=mat.id,
                         project_id=proj.id, stage_id=stg.id,
                         quantity=5.0, date=today),
                UsageLogV2(purchase_id=po2.id, material_id=mat.id,
                           project_id=proj.id, stage_id=stg.id,
                           quantity=7.0, cost=2100.0, date=today),
                # Ledger: billed 11,000; paid 4,000; voided credit ignored.
                SupplierLedger(supplier_id=sup.id, entry_type='debit',
                               amount=5000.0, reference_type='purchase_v2',
                               reference_id=po1.id, note='Unpaid purchase'),
                SupplierLedger(supplier_id=sup.id, entry_type='debit',
                               amount=6000.0, reference_type='purchase_v2',
                               reference_id=po2.id, note='Unpaid purchase'),
                SupplierLedger(supplier_id=sup.id, entry_type='credit',
                               amount=4000.0, reference_type='payment',
                               note='Paid'),
                SupplierLedger(supplier_id=sup.id, entry_type='credit',
                               amount=999.0, reference_type='payment',
                               note='Voided payment', is_void=True),
                OwnerPayment(project_id=proj.id, amount=25000.0,
                             date=today),
                Expense(project_id=proj.id, amount=1800.0, date=today,
                        remarks='Phase6 expense'),
                SubcontractPayment(subcontractor_id=sub.id,
                                   project_id=proj.id, stage_id=stg.id,
                                   amount=3000.0, date=today),
            ])
            db.session.commit()
            self.sup_id = sup.id
            self.proj_id = proj.id
            self.po1_id, self.po2_id = po1.id, po2.id

    # -- helpers ------------------------------------------------------
    def _get(self, url):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        return resp.get_json()['data']

    # -- reconciliation -------------------------------------------------
    def test_reconciliation_gaps_and_totals(self):
        data = self._get(
            f'/api/v1/reports/reconciliation?project_id={self.proj_id}')
        totals = data['totals']
        self.assertEqual(totals['purchased_minor'], 1100000)
        self.assertEqual(totals['delivered_value_minor'], 650000)
        self.assertEqual(totals['used_cost_minor'], 410000)
        # PO1 unused 6x500=3000; PO2 remaining 15x300=4500.
        self.assertEqual(totals['unused_value_minor'], 300000)
        self.assertEqual(totals['remaining_value_minor'], 450000)

        lines = {r['po_id']: r for r in data['lines']}
        self.assertEqual(lines[self.po1_id]['gaps'], ['unused_stock'])
        self.assertEqual(set(lines[self.po2_id]['gaps']),
                         {'awaiting_delivery', 'negative_stock'})
        self.assertEqual(data['gap_counts']['awaiting_delivery'], 1)
        self.assertEqual(data['gap_counts']['negative_stock'], 1)

    def test_reconciliation_supplier_summary(self):
        data = self._get(
            f'/api/v1/reports/reconciliation?project_id={self.proj_id}')
        self.assertEqual(len(data['suppliers']), 1)
        sup = data['suppliers'][0]
        self.assertEqual(sup['supplier_name'], 'Phase6 Supplier')
        self.assertEqual(sup['purchased_minor'], 1100000)
        self.assertEqual(sup['billed_minor'], 1100000)
        self.assertEqual(sup['paid_minor'], 400000)  # voided 999 excluded
        self.assertEqual(sup['payable_minor'], 700000)
        self.assertEqual(sup['advance_minor'], 0)

    # -- statements -----------------------------------------------------
    def test_supplier_statement_running_balance(self):
        data = self._get(
            f'/api/v1/reports/statements/supplier/{self.sup_id}')
        self.assertEqual(data['totals']['billed_minor'], 1100000)
        self.assertEqual(data['totals']['paid_minor'], 400000)
        self.assertEqual(data['totals']['balance_minor'], 700000)
        self.assertEqual(len(data['lines']), 3)  # voided row excluded
        self.assertEqual(data['lines'][-1]['running_balance_minor'], 700000)

        resp = self.client.get('/api/v1/reports/statements/supplier/999999')
        self.assertEqual(resp.status_code, 404)

    def test_project_statement_matches_story(self):
        statement = self._get(
            f'/api/v1/reports/statements/project/{self.proj_id}')
        story = self._get(f'/api/v1/projects/{self.proj_id}/story')
        self.assertEqual(statement['totals'], story['totals'])
        self.assertEqual(statement['totals']['received_minor'], 2500000)
        self.assertEqual(statement['totals']['expenses_minor'], 180000)
        self.assertEqual(statement['totals']['subcontract_minor'], 300000)
        kinds = {r['kind'] for r in statement['lines']}
        self.assertTrue({'purchase', 'receipt', 'expense', 'subcontract'}
                        <= kinds)

        resp = self.client.get('/api/v1/reports/statements/project/999999')
        self.assertEqual(resp.status_code, 404)

    # -- exports ----------------------------------------------------------
    def test_exports_csv_and_xlsx(self):
        resp = self.client.get(
            f'/api/v1/reports/reconciliation?project_id={self.proj_id}'
            '&format=csv')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/csv', resp.content_type)
        body = resp.get_data(as_text=True)
        self.assertIn(str(self.po1_id), body)
        self.assertIn('awaiting_delivery', body)

        resp = self.client.get(
            f'/api/v1/reports/reconciliation?project_id={self.proj_id}'
            '&format=xlsx')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('spreadsheetml', resp.content_type)
        from openpyxl import load_workbook
        import io
        wb = load_workbook(io.BytesIO(resp.data))
        ws = wb.active
        headers = [c.value for c in ws[1]]
        self.assertIn('po_id', headers)
        po_ids = {ws.cell(row=r, column=1).value
                  for r in range(2, ws.max_row + 1)}
        self.assertEqual(po_ids, {self.po1_id, self.po2_id})

    def test_v2_reports_page_renders(self):
        resp = self.client.get('/v2/reports')
        self.assertEqual(resp.status_code, 200)
