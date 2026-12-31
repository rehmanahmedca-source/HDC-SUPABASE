"""Entries section — multi-filter search (supplier/project/stage/
material/date/status crossed against each other) over purchases,
deliveries and usages, with price/qty/date per row.

Pins: AND-combined filters isolate exactly the matching rows;
delivery amounts value at the PO rate; usage rows carry stored
cost; type=all merges and sorts by date desc; void handling
(live default / void-only / all); bad inputs 400; pagination meta;
/v2/entries renders (expand target = PO detail endpoint).
"""

from datetime import date

from hdc.extensions import db
from hdc.models import (
    Delivery, MaterialV2, Project, PurchaseV2, Stage, Supplier,
    UsageLogV2,
)
from tests.qa_support import IsolatedAppTest


class ApiV1EntriesTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            sup_a = Supplier(name='Alpha Traders')
            sup_b = Supplier(name='Beta Supplies')
            cement = MaterialV2(name='Alpha Cement', unit='Bags')
            steel = MaterialV2(name='Beta Steel', unit='Tons')
            proj = Project(name='Entries Site', project_code='E-01')
            db.session.add_all([sup_a, sup_b, cement, steel, proj])
            db.session.flush()
            s1 = Stage(project_id=proj.id, name='Slab')
            s2 = Stage(project_id=proj.id, name='Walls')
            db.session.add_all([s1, s2])
            db.session.flush()

            def po(sup, mat, stg, qty, rate, total, day, challan,
                   void=False):
                row = PurchaseV2(
                    supplier_id=sup.id, material_id=mat.id,
                    project_id=proj.id, stage_id=stg.id, quantity=qty,
                    unit_price=rate, total_amount=total,
                    payment_status='unpaid', date=date(2026, 12, day),
                    challan_no=challan, is_void=void)
                db.session.add(row)
                db.session.flush()
                return row

            po1 = po(sup_a, cement, s1, 10, 500, 5000, 1, 'CH-1')
            po2 = po(sup_a, steel, s2, 4, 2000, 8000, 10, 'CH-2')
            po3 = po(sup_b, cement, s1, 6, 550, 3300, 20, 'CH-3',
                     void=True)
            db.session.add_all([
                Delivery(purchase_id=po1.id, material_id=cement.id,
                         project_id=proj.id, stage_id=s1.id, quantity=6,
                         date=date(2026, 12, 3)),
                Delivery(purchase_id=po2.id, material_id=steel.id,
                         project_id=proj.id, stage_id=s2.id, quantity=4,
                         date=date(2026, 12, 11)),
                UsageLogV2(purchase_id=po1.id, material_id=cement.id,
                           project_id=proj.id, stage_id=s1.id, quantity=2,
                           cost=1000.0, date=date(2026, 12, 5)),
            ])
            db.session.commit()
            self.sup_a, self.sup_b = sup_a.id, sup_b.id
            self.cement_id, self.steel_id = cement.id, steel.id
            self.proj_id = proj.id
            self.s1_id, self.s2_id = s1.id, s2.id
            self.po1_id, self.po2_id, self.po3_id = po1.id, po2.id, po3.id

    def _get(self, url):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        return resp.get_json()

    def _entries(self, qs):
        body = self._get('/api/v1/entries?' + qs)
        return body['data']['entries'], body['meta']

    # -- crossed filters ------------------------------------------------
    def test_crossed_filters_isolate_po(self):
        rows, _meta = self._entries(
            f'type=purchase&supplier_id={self.sup_a}'
            f'&project_id={self.proj_id}&stage_id={self.s1_id}'
            f'&material_id={self.cement_id}'
            '&date_from=2026-11-01&date_to=2026-12-31')
        self.assertEqual([r['id'] for r in rows], [self.po1_id])
        row = rows[0]
        self.assertEqual(row['amount_minor'], 500000)
        self.assertEqual(row['unit_price_minor'], 50000)
        self.assertEqual(row['quantity'], 10.0)
        self.assertEqual(row['date'], '2026-12-01')
        self.assertEqual(row['supplier_name'], 'Alpha Traders')
        self.assertEqual(row['material_name'], 'Alpha Cement')
        self.assertEqual(row['unit'], 'Bags')
        self.assertEqual(row['stage_name'], 'Slab')
        self.assertEqual(row['challan_no'], 'CH-1')

        # Same cross-filter, date window moved past PO1 → nothing.
        rows, _meta = self._entries(
            f'type=purchase&supplier_id={self.sup_a}'
            f'&material_id={self.cement_id}&date_from=2026-12-02')
        self.assertEqual(rows, [])

    def test_text_search_and_supplier_cross(self):
        rows, _ = self._entries('type=purchase&status=all&q=CH-3')
        self.assertEqual([r['id'] for r in rows], [self.po3_id])
        rows, _ = self._entries(
            f'type=purchase&status=all&supplier_id={self.sup_b}')
        self.assertEqual([r['id'] for r in rows], [self.po3_id])

    # -- types ------------------------------------------------------------
    def test_delivery_and_usage_rows(self):
        rows, _ = self._entries(
            f'type=delivery&supplier_id={self.sup_a}')
        self.assertEqual(len(rows), 2)
        # Date desc: PO2 delivery (11th) before PO1 delivery (3rd).
        self.assertEqual(rows[0]['purchase_id'], self.po2_id)
        self.assertEqual(rows[0]['amount_minor'], 800000)   # 4 x 2,000
        self.assertEqual(rows[1]['amount_minor'], 300000)   # 6 x 500

        rows, _ = self._entries('type=usage')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['amount_minor'], 100000)   # stored cost
        self.assertEqual(rows[0]['quantity'], 2.0)

    def test_type_all_merges_sorted(self):
        rows, meta = self._entries(
            f'type=all&supplier_id={self.sup_a}')
        kinds = [r['type'] for r in rows]
        self.assertEqual(kinds.count('purchase'), 2)
        self.assertEqual(kinds.count('delivery'), 2)
        self.assertEqual(kinds.count('usage'), 1)
        self.assertEqual(meta['total'], 5)
        # Newest first: the 11 Dec delivery leads.
        self.assertEqual(rows[0]['type'], 'delivery')
        self.assertEqual(rows[0]['date'], '2026-12-11')

    # -- status / validation / pagination ---------------------------------
    def test_status_modes(self):
        rows, meta = self._entries('type=purchase')
        self.assertEqual(meta['total'], 2)  # void PO3 hidden by default
        rows, _ = self._entries('type=purchase&status=void')
        self.assertEqual([r['id'] for r in rows], [self.po3_id])
        self.assertTrue(rows[0]['is_void'])
        rows, meta = self._entries('type=purchase&status=all')
        self.assertEqual(meta['total'], 3)

    def test_bad_inputs_400(self):
        resp = self.client.get('/api/v1/entries?type=banana')
        self.assertEqual(resp.status_code, 400)
        resp = self.client.get('/api/v1/entries?date_from=32-13-2026')
        self.assertEqual(resp.status_code, 400)
        resp = self.client.get('/api/v1/entries?status=maybe')
        self.assertEqual(resp.status_code, 400)

    def test_pagination(self):
        rows, meta = self._entries('type=purchase&status=all&per_page=2')
        self.assertEqual(len(rows), 2)
        self.assertEqual(meta['total'], 3)
        rows2, _ = self._entries(
            'type=purchase&status=all&per_page=2&page=2')
        self.assertEqual(len(rows2), 1)
        self.assertNotEqual(rows[0]['id'], rows2[0]['id'])

    def test_entries_page_renders(self):
        resp = self.client.get('/v2/entries')
        self.assertEqual(resp.status_code, 200)
