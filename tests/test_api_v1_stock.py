"""Fresh Start Phase 3 — stock chain: PO -> Delivery -> Usage.

Pins the PRD acceptance: chain pre-fill (movements inherit supplier,
material and scope from the PO — only quantity/challan/date are
sent), supplier-ledger billing written exactly as the legacy sync
does, over-delivery and negative-stock *prevention* with an
accountant/admin-only logged override, symmetric void/restore, and
stock balances as live projections.
"""

from hdc.extensions import db
from hdc.models import (
    Delivery, MaterialV2, Project, PurchaseV2, Stage, Supplier,
    SupplierLedger, UsageLogV2,
)
from tests.qa_support import IsolatedAppTest, establish_test_session


class ApiV1StockTest(IsolatedAppTest):
    def setUp(self):
        super().setUp()
        with self.app.app_context():
            sup = Supplier(name='Stock Supplier')
            mat = MaterialV2(name='Stock Cement', unit='Bags')
            proj = Project(name='Stock Site', project_code='STOCK-01')
            db.session.add_all([sup, mat, proj])
            db.session.flush()
            stg = Stage(project_id=proj.id, name='Slab')
            stg2 = Stage(project_id=proj.id, name='Walls')
            db.session.add_all([stg, stg2])
            db.session.commit()
            self.sup_id, self.mat_id = sup.id, mat.id
            self.proj_id = proj.id
            self.stg_id, self.stg2_id = stg.id, stg2.id

    # -- helpers ------------------------------------------------------
    def _post(self, url, payload=None, client=None, token=None):
        return (client or self.client).post(
            url, json=payload or {},
            headers={'X-CSRFToken': token or self.token})

    def _make_po(self, quantity=10, unit_price=500, **extra):
        payload = {
            'supplier_id': self.sup_id, 'material_id': self.mat_id,
            'project_id': self.proj_id, 'stage_id': self.stg_id,
            'quantity': quantity, 'unit_price': unit_price,
        }
        payload.update(extra)
        resp = self._post('/api/v1/purchase-orders', payload)
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        return resp.get_json()['data']

    def _client_for_role(self, username, role):
        from hdc.models.auth import HDCUser
        from hdc.services import supabase_auth
        with self.app.app_context():
            user = HDCUser(username=username, role=role)
            db.session.add(user)
            db.session.flush()
            supabase_auth.provision_user(user, 'ApiV1-Phase3#2026')
            db.session.commit()
            user_id = user.id
        client = self.app.test_client()
        with client.session_transaction() as session:
            session.clear()
        establish_test_session(client, user_id, csrf_token='api-v1-csrf')
        return client

    # -- PO creation ----------------------------------------------------
    def test_po_create_ledger_and_validation(self):
        po = self._make_po(quantity=10, unit_price=500)
        self.assertEqual(po['total_minor'], 500000)
        self.assertEqual(po['unit_price_minor'], 50000)
        self.assertEqual(po['delivered_qty'], 0.0)
        self.assertEqual(po['remaining_to_deliver'], 10.0)

        with self.app.app_context():
            debits = SupplierLedger.query.filter_by(
                reference_type='purchase_v2', reference_id=po['id'],
                entry_type='debit', is_void=False).all()
            self.assertEqual(len(debits), 1)  # exactly the legacy sync row
            self.assertEqual(debits[0].amount, 5000.0)

        # Stage from another project is refused.
        with self.app.app_context():
            other = Project(name='Other Site', project_code='OTHER-01')
            db.session.add(other)
            db.session.flush()
            other_stage = Stage(project_id=other.id, name='Elsewhere')
            db.session.add(other_stage)
            db.session.commit()
            other_stage_id = other_stage.id
        resp = self._post('/api/v1/purchase-orders', {
            'supplier_id': self.sup_id, 'material_id': self.mat_id,
            'project_id': self.proj_id, 'stage_id': other_stage_id,
            'quantity': 1, 'unit_price': 10})
        self.assertEqual(resp.status_code, 400)

        for bad in ({'supplier_id': 999999}, {'material_id': 999999},
                    {'quantity': 0}, {'quantity': -1}, {'unit_price': -5}):
            payload = {
                'supplier_id': self.sup_id, 'material_id': self.mat_id,
                'project_id': self.proj_id, 'stage_id': self.stg_id,
                'quantity': 1, 'unit_price': 10}
            payload.update(bad)
            resp = self._post('/api/v1/purchase-orders', payload)
            self.assertEqual(resp.status_code, 400, bad)

    def test_po_create_with_minor_price_input(self):
        po = self._make_po(quantity=4, unit_price=None,
                           unit_price_minor=25050)
        self.assertEqual(po['unit_price'], 250.5)
        self.assertEqual(po['total_minor'], 100200)

    # -- chained deliveries / usages --------------------------------------
    def test_chain_prefill_delivery_usage_and_projections(self):
        po = self._make_po(quantity=10, unit_price=500)

        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries", {
            'quantity': 6, 'challan_no': 'CH-9', 'date': '2026-03-03'})
        self.assertEqual(resp.status_code, 201, resp.get_data(as_text=True))
        delivery = resp.get_json()['data']
        # Scope + material inherited from the PO, never sent by the client.
        self.assertEqual(delivery['purchase_id'], po['id'])
        self.assertIn('CH-9', delivery['notes'])

        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/usages", {
            'quantity': 4, 'date': '2026-03-05'})
        self.assertEqual(resp.status_code, 201)
        usage = resp.get_json()['data']
        self.assertEqual(usage['cost_minor'], 200000)

        with self.app.app_context():
            d = Delivery.query.get(delivery['id'])
            self.assertEqual((d.project_id, d.stage_id, d.material_id),
                             (self.proj_id, self.stg_id, self.mat_id))
            u = UsageLogV2.query.get(usage['id'])
            self.assertEqual((u.project_id, u.stage_id), (self.proj_id, self.stg_id))

        detail = self.client.get(
            f"/api/v1/purchase-orders/{po['id']}").get_json()['data']
        self.assertEqual((detail['delivered_qty'], detail['used_qty'],
                          detail['balance_qty'], detail['remaining_to_deliver']),
                         (6.0, 4.0, 2.0, 4.0))
        self.assertEqual(len(detail['deliveries']), 1)
        self.assertEqual(len(detail['usages']), 1)

    def test_chain_events_in_sequence_with_totals(self):
        po = self._make_po(quantity=10, unit_price=500, date='2026-03-01')
        self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries",
                   {'quantity': 6, 'date': '2026-03-03'})
        self._post(f"/api/v1/purchase-orders/{po['id']}/usages",
                   {'quantity': 4, 'date': '2026-03-05'})

        payload = self.client.get(
            f"/api/v1/purchase-orders/{po['id']}/chain").get_json()
        self.assertTrue(payload['ok'])
        kinds = [e['kind'] for e in payload['data']['events']]
        self.assertEqual(kinds[:3], ['purchase', 'delivery', 'usage'])
        self.assertIn('billed', kinds)
        totals = payload['data']['totals']
        self.assertEqual(totals['ordered_minor'], 500000)
        self.assertEqual(totals['delivered_qty'], 6.0)
        self.assertEqual(totals['used_qty'], 4.0)
        self.assertEqual(totals['balance_qty'], 2.0)
        self.assertTrue(payload['data']['events'][0]['title']
                        .startswith('Ordered 10.00'))

        flipped = self.client.get(
            f"/api/v1/purchase-orders/{po['id']}/chain",
            query_string={'order': 'new'}).get_json()
        self.assertTrue(flipped['data']['newest_first'])
        self.assertEqual(flipped['data']['events'][0]['kind'], 'billed')

        resp = self.client.get('/api/v1/purchase-orders/999999/chain')
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.get_json()['error']['code'], 'not_found')

    # -- prevention + overrides --------------------------------------------
    def test_over_delivery_prevented_then_admin_override_logged(self):
        po = self._make_po(quantity=5)
        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries",
                          {'quantity': 5})
        self.assertEqual(resp.status_code, 201)

        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries",
                          {'quantity': 1})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()['error']['code'], 'over_delivery')

        # Operator preset cannot override, even with a reason.
        operator = self._client_for_role('v1-manager3', 'manager')
        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries",
                          {'quantity': 1,
                           'override_reason': 'site urgently needs it'},
                          client=operator, token='api-v1-csrf')
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.get_json()['error']['code'],
                         'override_forbidden')

        # Admin with a reason succeeds; the reason lands on the record.
        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries",
                          {'quantity': 1,
                           'override_reason': 'supplier short-shipped earlier'})
        self.assertEqual(resp.status_code, 201)
        self.assertIn('Override beyond ordered quantity',
                      resp.get_json()['data']['notes'])
        self.assertIn('supplier short-shipped earlier',
                      resp.get_json()['data']['notes'])

    def test_negative_stock_prevented_then_override(self):
        po = self._make_po(quantity=10)
        self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries",
                   {'quantity': 3})

        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/usages",
                          {'quantity': 4})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()['error']['code'], 'negative_stock')

        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/usages",
                          {'quantity': 3})
        self.assertEqual(resp.status_code, 201)

        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/usages",
                          {'quantity': 1,
                           'override_reason': 'reused stock from store'})
        self.assertEqual(resp.status_code, 201)

        detail = self.client.get(
            f"/api/v1/purchase-orders/{po['id']}").get_json()['data']
        self.assertEqual(detail['balance_qty'], -1.0)  # explicit, visible

        stock = self.client.get(
            '/api/v1/stock',
            query_string={'project_id': self.proj_id}).get_json()
        row = [r for r in stock['data'] if r['purchase_id'] == po['id']][0]
        self.assertTrue(row['negative'])
        self.assertEqual(row['balance'], -1.0)

    # -- void / restore symmetry --------------------------------------------
    def test_void_restore_symmetry_and_po_ledger(self):
        po = self._make_po(quantity=10)
        d = self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries",
                       {'quantity': 6}).get_json()['data']
        u = self._post(f"/api/v1/purchase-orders/{po['id']}/usages",
                       {'quantity': 6}).get_json()['data']

        # Voiding the delivery while the usage is live would go negative.
        resp = self._post(f"/api/v1/deliveries/{d['id']}/void")
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()['error']['code'], 'negative_stock')

        # Void the usage first: delivery void now succeeds; both restore.
        resp = self._post(f"/api/v1/usages/{u['id']}/void")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()['data']['is_void'])
        resp = self._post(f"/api/v1/usages/{u['id']}/void")
        self.assertEqual(resp.status_code, 409)

        resp = self._post(f"/api/v1/deliveries/{d['id']}/void")
        self.assertEqual(resp.status_code, 200)
        resp = self._post(f"/api/v1/deliveries/{d['id']}/restore")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()['data']['is_void'])
        resp = self._post(f"/api/v1/usages/{u['id']}/restore")
        self.assertEqual(resp.status_code, 200)

        # PO void takes its unpaid billing with it; restore brings both back.
        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/void")
        self.assertEqual(resp.status_code, 200)
        with self.app.app_context():
            active = SupplierLedger.query.filter_by(
                reference_id=po['id'], entry_type='debit',
                is_void=False).count()
            self.assertEqual(active, 0)
            self.assertTrue(PurchaseV2.query.get(po['id']).is_void)

        # Movements against a voided PO are refused.
        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/deliveries",
                          {'quantity': 1})
        self.assertEqual(resp.status_code, 409)

        resp = self._post(f"/api/v1/purchase-orders/{po['id']}/restore")
        self.assertEqual(resp.status_code, 200)
        with self.app.app_context():
            active = SupplierLedger.query.filter_by(
                reference_id=po['id'], entry_type='debit',
                is_void=False).count()
            self.assertEqual(active, 1)

    # -- misc -----------------------------------------------------------------
    def test_po_list_filters_and_viewer_readonly(self):
        po = self._make_po(quantity=3)
        payload = self.client.get(
            '/api/v1/purchase-orders',
            query_string={'q': 'Stock Cement'}).get_json()
        self.assertEqual(payload['meta']['total'], 1)

        payload = self.client.get(
            '/api/v1/purchase-orders',
            query_string={'project_id': self.proj_id}).get_json()
        self.assertEqual(payload['meta']['total'], 1)

        viewer = self._client_for_role('v1-staff3', 'staff')
        resp = viewer.get('/api/v1/purchase-orders')
        self.assertEqual(resp.status_code, 200)
        resp = self._post('/api/v1/purchase-orders', {
            'supplier_id': self.sup_id, 'material_id': self.mat_id,
            'project_id': self.proj_id, 'stage_id': self.stg_id,
            'quantity': 1, 'unit_price': 1},
            client=viewer, token='api-v1-csrf')
        self.assertEqual(resp.status_code, 403)

    def test_stock_view_page(self):
        resp = self.client.get('/v2/stock')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('id="v2-view"', resp.get_data(as_text=True))
