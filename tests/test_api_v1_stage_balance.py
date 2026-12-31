"""Stage balance — delivered / used / lying per (project, stage, material).

Pins the owner's question: when material is delivered to a specific
stage and half is used, how much reached that stage, how much was
consumed, how much is lying there — quantities AND money (each PO
at its own rate; remaining value = delivered value - used cost).
Negative remaining is flagged, voided rows excluded, unknown
project/stage ids 404.
"""

from hdc.extensions import db
from hdc.models import (
    Delivery, MaterialV2, Project, PurchaseV2, Stage, Supplier,
    UsageLogV2,
)
from hdc.utils.dates import _pkt_today
from tests.qa_support import IsolatedAppTest


class ApiV1StageBalanceTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        today = _pkt_today()
        with self.app.app_context():
            sup = Supplier(name='StageBal Supplier')
            cement = MaterialV2(name='StageBal Cement', unit='Bags')
            steel = MaterialV2(name='StageBal Steel', unit='Tons')
            proj = Project(name='StageBal Site', project_code='SB-01')
            db.session.add_all([sup, cement, steel, proj])
            db.session.flush()
            s1 = Stage(project_id=proj.id, name='Slab')
            s2 = Stage(project_id=proj.id, name='Walls')
            db.session.add_all([s1, s2])
            db.session.flush()

            def po(mat, qty, rate, total):
                row = PurchaseV2(
                    supplier_id=sup.id, material_id=mat.id,
                    project_id=proj.id, quantity=qty, unit_price=rate,
                    total_amount=total, payment_status='unpaid',
                    date=today)
                db.session.add(row)
                db.session.flush()
                return row

            po1 = po(cement, 10, 500, 5000)    # rate 500
            po2 = po(cement, 5, 600, 3000)     # rate 600 (second PO)
            po3 = po(steel, 4, 1000, 4000)
            db.session.add_all([
                # Slab: cement delivered 10 @500 + 5 @600 = 15
                Delivery(purchase_id=po1.id, material_id=cement.id,
                         project_id=proj.id, stage_id=s1.id, quantity=10,
                         date=today),
                Delivery(purchase_id=po2.id, material_id=cement.id,
                         project_id=proj.id, stage_id=s1.id, quantity=5,
                         date=today),
                # Slab used: 4 (cost 2000) + 1 (cost 600)
                UsageLogV2(purchase_id=po1.id, material_id=cement.id,
                           project_id=proj.id, stage_id=s1.id, quantity=4,
                           cost=2000.0, date=today),
                UsageLogV2(purchase_id=po2.id, material_id=cement.id,
                           project_id=proj.id, stage_id=s1.id, quantity=1,
                           cost=600.0, date=today),
                # Walls: steel delivered 1, used 2 -> negative lying
                Delivery(purchase_id=po3.id, material_id=steel.id,
                         project_id=proj.id, stage_id=s2.id, quantity=1,
                         date=today),
                UsageLogV2(purchase_id=po3.id, material_id=steel.id,
                           project_id=proj.id, stage_id=s2.id, quantity=2,
                           cost=2000.0, date=today),
                # Voided delivery must not count.
                Delivery(purchase_id=po1.id, material_id=cement.id,
                         project_id=proj.id, stage_id=s1.id, quantity=99,
                         date=today, is_void=True),
            ])
            db.session.commit()
            self.proj_id = proj.id
            self.s1_id, self.s2_id = s1.id, s2.id

    def _rows(self, qs=''):
        resp = self.client.get('/api/v1/stock/stage-balances' + qs)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        return resp.get_json()['data']

    def test_stage_slab_half_used_half_lying(self):
        rows = self._rows(f'?stage_id={self.s1_id}')
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['material_name'], 'StageBal Cement')
        self.assertEqual(row['delivered_qty'], 15.0)
        self.assertEqual(row['used_qty'], 5.0)
        self.assertEqual(row['remaining_qty'], 10.0)
        # 10x500 + 5x600 = 8,000 delivered; used 2,600; lying 5,400.
        self.assertEqual(row['delivered_value_minor'], 800000)
        self.assertEqual(row['used_cost_minor'], 260000)
        self.assertEqual(row['remaining_value_minor'], 540000)
        # Weighted rate 800000/15 = 53,333.33 -> 53333 minor.
        self.assertEqual(row['rate_minor'], 53333)
        self.assertEqual(row['po_count'], 2)
        self.assertFalse(row['negative'])

    def test_project_wide_and_negative_flag(self):
        rows = self._rows(f'?project_id={self.proj_id}')
        by_stage = {r['stage_name']: r for r in rows}
        self.assertEqual(set(by_stage), {'Slab', 'Walls'})
        walls = by_stage['Walls']
        self.assertEqual(walls['remaining_qty'], -1.0)
        self.assertTrue(walls['negative'])
        self.assertEqual(walls['remaining_value_minor'], -100000)

    def test_unknown_ids_404(self):
        resp = self.client.get('/api/v1/stock/stage-balances?stage_id=999999')
        self.assertEqual(resp.status_code, 404)
        resp = self.client.get(
            '/api/v1/stock/stage-balances?project_id=999999')
        self.assertEqual(resp.status_code, 404)

    def test_stock_page_has_stage_balance_card(self):
        resp = self.client.get('/v2/stock')
        self.assertEqual(resp.status_code, 200)
        from pathlib import Path
        app_js = Path('static/hdc/js/v2/app.js').read_text()
        self.assertIn('stage-balances', app_js)
        self.assertIn('Stage balance', app_js)

    def test_v2_scripts_are_cache_busted(self):
        # A stale cached app.js once hid the whole card from the owner.
        # The script URLs must also RESOLVE: Flask's static folder is
        # static/hdc at /hdc_static, so the filename is js/v2/... — an
        # 'hdc/js/v2/...' filename 404s (/hdc_static/hdc/js/v2/...) and
        # every /v2 page sits on "Loading…" (found by screen E2E: the
        # HTML crawl never fetched subresources).
        resp = self.client.get('/v2/stock')
        self.assertEqual(resp.status_code, 200)
        body = resp.get_data(as_text=True)
        self.assertIn('/hdc_static/js/v2/app.js?v=', body)
        self.assertNotIn('/hdc_static/hdc/', body)
        for name in ('api.js', 'components.js', 'app.js'):
            r = self.client.get(f'/hdc_static/js/v2/{name}')
            self.assertEqual(r.status_code, 200, name)

    def test_legacy_sidebar_links_to_new_stock_page(self):
        from hdc.core.navigation import build_sections
        with self.app.test_request_context('/'):
            sections = build_sections()
        links = [row for sec in sections for row in sec['links']]
        mine = [r for r in links if r['label'] == 'Stage Balance (New)']
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]['href'], '/v2/stock')
